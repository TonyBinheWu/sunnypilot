// Offline C3X/C4 replay adapter for the SNPE C++ API. Each handle is single-threaded.
#include <cstdio>
#include <exception>
#include <memory>
#include <stdexcept>
#include <string>
#include "DlContainer/IDlContainer.hpp"
#include "DlSystem/DlError.hpp"
#include "DlSystem/ITensorFactory.hpp"
#include "DlSystem/TensorMap.hpp"
#include "SNPE/SNPEBuilder.hpp"
#include "SNPE/SNPEFactory.hpp"

namespace {
struct Model {
  std::unique_ptr<zdl::DlContainer::IDlContainer> container;
  std::unique_ptr<zdl::SNPE::SNPE> engine;
  std::unique_ptr<zdl::DlSystem::ITensor> input;
  std::string in_name, out_name;
};

bool matches(const zdl::DlSystem::TensorShape &shape, const size_t *dims, size_t rank) {
  if (shape.rank() != rank) return false;
  for (size_t i = 0; i < rank; ++i) if (shape[i] != dims[i]) return false;
  return true;
}

std::runtime_error sdk_error(const char *message) {
  const char *detail = zdl::DlSystem::getLastErrorString();
  return std::runtime_error(detail && *detail ? std::string(message) + ": " + detail : message);
}
}  // namespace

extern "C" void *scene_dsp_open(const char *path, const char *in_name, const char *out_name,
                                const size_t *dims, size_t rank, char *error, size_t size) {
  try {
    const auto dsp = zdl::DlSystem::Runtime_t::DSP;
    if (!zdl::SNPE::SNPEFactory::isRuntimeAvailable(dsp)) throw sdk_error("Hexagon DSP unavailable");
    auto m = std::make_unique<Model>();
    m->container = zdl::DlContainer::IDlContainer::open(std::string(path));
    if (!m->container) throw sdk_error("cannot open DLC");
    zdl::SNPE::SNPEBuilder builder(m->container.get());
    m->engine = builder.setRuntimeProcessor(dsp).setCPUFallbackMode(false).build();
    if (!m->engine) throw sdk_error("DSP-only DLC build failed");
    auto inputs = m->engine->getInputTensorNames();
    auto outputs = m->engine->getOutputTensorNames();
    if (!inputs || !outputs || (*inputs).size() != 1 || (*outputs).size() != 1 ||
        std::string((*inputs).at(0)) != in_name || std::string((*outputs).at(0)) != out_name)
      throw std::runtime_error("single named input/output required; DLC and contract disagree");
    auto shape = m->engine->getInputDimensions(in_name);
    if (!shape || !matches(*shape, dims, rank)) throw std::runtime_error("input shape mismatch");
    m->input = zdl::SNPE::SNPEFactory::getTensorFactory().createTensor(*shape);
    if (!m->input) throw sdk_error("cannot allocate input");
    m->in_name = in_name;
    m->out_name = out_name;
    return m.release();
  } catch (const std::exception &e) { std::snprintf(error, size, "%s", e.what()); return nullptr; }
}

extern "C" int scene_dsp_run(void *model, const float *input, size_t n, float *output, size_t count,
                             const size_t *dims, size_t rank, char *error, size_t size) {
  try {
    auto *m = static_cast<Model *>(model);
    if (m->input->getSize() != n) throw std::runtime_error("input size mismatch");
    for (auto it = m->input->begin(); it != m->input->end(); ++it) *it = *input++;
    zdl::DlSystem::TensorMap feed, result;
    feed.add(m->in_name.c_str(), m->input.get());
    if (!m->engine->execute(feed, result)) throw sdk_error("DSP execute failed");
    auto tensor = result.getTensor(m->out_name.c_str());
    if (!tensor || tensor->getSize() != count || !matches(tensor->getShape(), dims, rank))
      throw std::runtime_error("output shape mismatch");
    for (auto it = tensor->cbegin(); it != tensor->cend(); ++it) *output++ = *it;
    return 1;
  } catch (const std::exception &e) { std::snprintf(error, size, "%s", e.what()); return 0; }
}

extern "C" void scene_dsp_close(void *model) { delete static_cast<Model *>(model); }
