// Springbok owns the libusb handle for the worker lifetime. A Python thread
// cannot enforce a 5 ms sample deadline during a large pickle load or GC.
#ifndef _GNU_SOURCE
#define _GNU_SOURCE
#endif
#include <errno.h>
#include <sched.h>
#include <fcntl.h>
#include <pthread.h>
#include <stdint.h>
#include <stdatomic.h>
#include <linux/usbdevice_fs.h>
#include <sys/ioctl.h>
#include <stdio.h>
#include <string.h>
#include <sys/file.h>
#include <time.h>
#include <unistd.h>

typedef int (*transfer_fn)(void *, uint8_t, uint8_t, uint16_t, uint16_t, unsigned char *, uint16_t, unsigned int);
// Use a synchronous EP0 request on the existing Linux usbfs descriptor.
// No second device open, interface claim, event loop or URB reaping.
int chestnut_status(void *handle, uint8_t type, uint8_t request, uint16_t value, uint16_t index,
                    unsigned char *data, uint16_t length, unsigned int timeout) {
  // AGNOS CONFIG_HZ=100. A one-tick usbfs wait can expire on the very
  // next tick. Allow for the partial tick in the kernel only. The independent
  // CLOCK_MONOTONIC deadline below always terminates the worker at 5 ms.
  struct usbdevfs_ctrltransfer status = {.bRequestType = type, .bRequest = request, .wValue = value,
    .wIndex = index, .wLength = length, .timeout = timeout + 10U, .data = data};
  return ioctl((int)(intptr_t)handle, USBDEVFS_CONTROL, &status);
}

static pthread_mutex_t mutex = PTHREAD_MUTEX_INITIALIZER;
static pthread_cond_t changed;
static int64_t stamp, deadline;
static int voltage, current, lock_fd;
static void *bridge;
static transfer_fn transfer;
static int min_mv, cutoff_uw, timeout_ms, gap_ms;
static const char *trip_path;
// Only the polling thread owns a completed sample. Never present a previous
// sample as the cause of a timer or scheduling failure.
static _Thread_local int sample_mv, sample_ma, sample_fault = -1;

static int64_t now_ns(void) {
  struct timespec ts;
  if (clock_gettime(CLOCK_MONOTONIC, &ts) != 0) return -1;
  return (int64_t)ts.tv_sec * 1000000000 + ts.tv_nsec;
}

// Monotonic timestamps are diagnostic only. Neither producer can arm a
// deadline through these fields or wait for the other to report progress.
static _Atomic int64_t last_valid, sample_start, io_start, io_end, phase_start;
static _Atomic int phase, sample_phase, deadline_kind;
static const char *const phases[] = {"load", "upload", "graph", "readback", "check", "idle"};

void chestnut_phase(int value) {
  if (value >= 0 && value < 6) {
    phase_start = now_ns();
    phase = value;
  }
}

static void stop_worker(const char *reason, int64_t elapsed) {
  // Creation is the interlock. A missing or partial diagnostic never permits a restart.
  int fd = open(trip_path, O_CREAT | O_EXCL | O_WRONLY | O_CLOEXEC | O_NOFOLLOW | O_NONBLOCK, 0600);
  if (fd >= 0) {
    char record[512];
    int n = snprintf(record, sizeof(record), "bridge %s elapsed_us=%lld mv=%d ma=%d fault=%d cutoff_uw=%d "
                     "timer=%s from=%s phase=%s mono_us=%lld phase_us=%lld valid_us=%lld start_us=%lld io_us=%lld done_us=%lld\n",
                     reason, (long long)(elapsed / 1000), sample_mv, sample_ma, sample_fault, cutoff_uw,
                     deadline_kind ? "sample" : "gap", phases[sample_phase], phases[phase],
                     (long long)(now_ns()/1000), (long long)(phase_start/1000), (long long)(last_valid/1000),
                     (long long)(sample_start/1000), (long long)(io_start/1000), (long long)(io_end/1000));
    if (n > 0 && (size_t)n < sizeof(record)) {
      ssize_t written = write(fd, record, (size_t)n);
      (void)written;
    }
    close(fd);
  }
  dprintf(2, "Chestnut watchdog: %s (%lld us)\n", reason, (long long)(elapsed / 1000));
  _exit(78);
}

// modeld pins itself and its children to CPU7 at FIFO54. Never queue
// the watchdog behind the model on that core. Use the C4 background pool,
// below planner, controls and pandad. Mock transports need no RT privileges.
static void schedule_watch(int priority) {
  if (transfer != chestnut_status) return;
  cpu_set_t cores;
  CPU_ZERO(&cores);
  CPU_SET(1, &cores);
  CPU_SET(2, &cores);
  struct sched_param param = {.sched_priority = priority};
  if (pthread_setaffinity_np(pthread_self(), sizeof(cores), &cores) ||
      pthread_setschedparam(pthread_self(), SCHED_RR, &param)) stop_worker("watchdog scheduling", 0);
}

static void arm(int64_t until, int sample_timer) {
  pthread_mutex_lock(&mutex);
  deadline_kind = sample_timer;
  deadline = until;
  pthread_cond_signal(&changed);
  pthread_mutex_unlock(&mutex);
}

// A blocked ioctl cannot enforce its own deadline. Recheck under the lock
// after every wake so that a completed sample cannot trip an obsolete timer.
static void *supervise(void *unused) {
  (void)unused;
  schedule_watch(9);
  pthread_mutex_lock(&mutex);
  for (;;) {
    int64_t now = now_ns();
    if (now < 0 || now >= deadline) stop_worker("deadline overrun", now - deadline);
    struct timespec until = {deadline / 1000000000, deadline % 1000000000};
    int rc = pthread_cond_timedwait(&changed, &mutex, &until);
    if (rc && rc != ETIMEDOUT) stop_worker("clock failure", rc);
  }
  return NULL;
}

// Return a reason even when the transfer was successful but too late.
static const char *poll_bridge(int64_t *elapsed) {
  sample_mv = sample_ma = 0;
  sample_fault = -1;
  unsigned char data[8] = {0};
  int64_t start = now_ns();
  if (start < 0 || (stamp && start - stamp >= gap_ms * 1000000LL)) return "sample gap";
  int64_t limit = start + timeout_ms * 1000000LL;
  if (stamp && stamp + gap_ms * 1000000LL < limit) limit = stamp + gap_ms * 1000000LL;
  sample_phase = phase;
  sample_start = start;
  io_start = io_end = 0;
  arm(limit, limit == start + timeout_ms * 1000000LL);
  if (flock(lock_fd, LOCK_EX | LOCK_NB)) return "bus busy";
  io_start = now_ns();
  int n = transfer(bridge, 0xc0, 0xc0, 0, 0, data, sizeof(data), timeout_ms);
  io_end = now_ns();
  if (flock(lock_fd, LOCK_UN)) return "bus unlock";
  int64_t end = now_ns();
  *elapsed = end - start;
  if (n < 5 || n > 8) return "USB status";
  if (start < 0 || end < start || *elapsed > timeout_ms * 1000000LL) return "late sample";
  if (stamp && (start < stamp || end - stamp >= gap_ms * 1000000LL)) return "sample gap";
  if (!access(trip_path, F_OK) || errno != ENOENT) return "latched";
  int mv = data[0] | (data[1] << 8);
  int ma = (int16_t)(data[2] | (data[3] << 8));
  sample_mv = mv;
  sample_ma = ma;
  sample_fault = data[4];
  if (data[4] || mv < min_mv || mv > 16000 || ma <= 0) return "supply fault";
  if ((mv < 12000 ? 12000 : mv) * ma >= cutoff_uw) return "input reserve";
  pthread_mutex_lock(&mutex);
  last_valid = start;
  deadline_kind = 0;
  deadline = start + gap_ms * 1000000LL;
  pthread_cond_signal(&changed);
  stamp = start;
  voltage = mv;
  current = ma;
  pthread_mutex_unlock(&mutex);
  return NULL;
}

static void *monitor(void *unused) {
  (void)unused;
  schedule_watch(8);
  for (;;) {
    int64_t elapsed = 0;
    const char *reason = poll_bridge(&elapsed);
    if (reason) stop_worker(reason, elapsed);
    struct timespec delay = {0, 20000000};
    nanosleep(&delay, NULL);
  }
  return NULL;
}

int chestnut_latest(int *mv, int *ma) {
  pthread_mutex_lock(&mutex);
  int64_t start = stamp;
  *mv = voltage;
  *ma = current;
  pthread_mutex_unlock(&mutex);
  int64_t now = now_ns();
  return !start ? 0 : (now >= start && now - start < gap_ms * 1000000LL ? 1 : -1);
}

int chestnut_start(void *handle, transfer_fn fn, const char *bus, const char *trip,
                   int minimum_mv, int limit_uw, int timeout, int gap) {
  if (bridge || !handle || !fn || !bus || !trip || minimum_mv < 11900 ||
      limit_uw <= 0 || limit_uw > 115000000 || timeout <= 0 || timeout > 5 || gap <= 0 || gap > 50) return -1;
  lock_fd = open(bus, O_CREAT | O_RDWR | O_CLOEXEC | O_NOFOLLOW, 0666);
  if (lock_fd < 0) return -1;
  bridge = handle;
  transfer = fn;
  trip_path = strdup(trip);
  if (!trip_path) return -1;
  min_mv = minimum_mv;
  cutoff_uw = limit_uw;
  timeout_ms = timeout;
  gap_ms = gap;
  pthread_condattr_t attr;
  if (pthread_condattr_init(&attr) || pthread_condattr_setclock(&attr, CLOCK_MONOTONIC) ||
      pthread_cond_init(&changed, &attr)) return -1;
  pthread_condattr_destroy(&attr);
  deadline = now_ns() + gap_ms * 1000000LL;
  pthread_t timer, thread;
  if (pthread_create(&timer, NULL, supervise, NULL) || pthread_detach(timer)) return -1;
  if (pthread_create(&thread, NULL, monitor, NULL)) return -1;
  return pthread_detach(thread);
}
