// One monitor per isolated GPU process. Runs even while Python holds the GIL.
#include <errno.h>
#include <fcntl.h>
#include <pthread.h>
#include <stdatomic.h>
#include <stdint.h>
#include <sys/resource.h>
#include <stdio.h>
#include <sys/file.h>
#include <time.h>
#include <unistd.h>
#include <libusb-1.0/libusb.h>

static pthread_mutex_t lock = PTHREAD_MUTEX_INITIALIZER;
static pthread_t thread;
static atomic_int running;
static atomic_int copying, polling;
static int bus = -1;
static char trip_path[256];
static libusb_device_handle *handle;
static int budget;
static int64_t stamp;
static int voltage, current;

static int64_t now_ns(void) {
  struct timespec t;
  if (clock_gettime(CLOCK_MONOTONIC, &t) != 0) return -1;
  return (int64_t)t.tv_sec * 1000000000LL + t.tv_nsec;
}

static void stop_worker(const char *reason, int detail) {
  int fd = open(trip_path, O_WRONLY | O_CREAT | O_EXCL | O_CLOEXEC, 0600);
  if (fd >= 0) {
    dprintf(fd, "Chestnut: %s (%d)", reason, detail);
    close(fd);
  }
  _exit(78);
}

static void poll_supply(void) {
  const int64_t entered = now_ns();
  for (int attempt = 0; attempt < 2; ++attempt) {
    unsigned char buf[8] = {0};
    int64_t start = now_ns();
    if (start <= 0 || access(trip_path, F_OK) == 0 || errno != ENOENT) stop_worker("clock or latch", 0);
    if (flock(bus, LOCK_EX | LOCK_NB)) stop_worker("USB bus occupied", errno);
    int rc = libusb_control_transfer(handle, 0xc0, 0xc0, 0, 0, buf, sizeof(buf), 10);
    int64_t finish = now_ns();
    if (flock(bus, LOCK_UN)) stop_worker("USB lock", errno);
    if (rc < 5 || rc > 8) stop_worker("USB status", rc);
    if (entered <= 0 || start < entered || finish < start || finish - entered >= 50000000) stop_worker("poll clock or deadline", 0);
    if (stamp && (start < stamp || finish - stamp >= 50000000)) stop_worker("gap us", (int)((finish-stamp)/1000));
    int mv = buf[0] | (buf[1] << 8);
    int ma = (int16_t)(buf[2] | (buf[3] << 8));
    if (buf[4]) stop_worker("supply fault", buf[4]);
    if (mv < 11900 || mv > 16000) stop_worker("mV", mv);
    if (ma <= 0 || (mv < 12000 ? 12000 : mv)*ma >= budget) stop_worker("mA", ma);
    if (mv*ma >= budget - 5000000) stop_worker("board mW", mv*ma/1000);
    // An unsafe reading, timeout or short transfer always trips above. A
    // successful but late transfer is never published. Resample once inside
    // the original 50 ms window without sleeping or refreshing the timestamp.
    if (finish - start > 5000000) {
      if (attempt == 0 && (!stamp || finish - stamp < 45000000)) continue;
      stop_worker("sample us", (int)((finish-start)/1000));
    }
    pthread_mutex_lock(&lock);
    stamp = start;
    voltage = mv;
    current = ma;
    pthread_mutex_unlock(&lock);
    return;
  }
}

// Only the single model owner submits weight blocks. Never make power checks
// depend on a Python callback, the GIL, or a GPU fence making progress.
static void pause_briefly(void) {
  struct timespec delay = {.tv_nsec = 100000};
  nanosleep(&delay, NULL);
}

int chestnut_begin_copy(void) {
  int64_t start = now_ns();
  while (atomic_load(&running)) {
    if (atomic_exchange(&copying, 1)) return -1;
    if (!atomic_load(&polling)) return 0;
    atomic_store(&copying, 0);
    int64_t now = now_ns();
    if (now <= 0 || now < start || now-start >= 25000000) return -1;
    pause_briefly();
  }
  return -1;
}

void chestnut_end_copy(void) {
  atomic_store(&copying, 0);
}

static void *monitor(void *unused) {
  (void)unused;
  // Linux nice applies to this thread only. Leave realtime control threads ahead.
  // Unprivileged hosts retain their original scheduling and all deadlines.
  if (getpriority(PRIO_PROCESS, 0) > -5) (void)setpriority(PRIO_PROCESS, 0, -5);
  while (atomic_load(&running)) {
    // Reserve 10 ms each for waiting and up to two transfers. A late
    // success still cannot refresh the sample until a <=5 ms read arrives.
    struct timespec delay = {.tv_nsec = 10000000};
    while (nanosleep(&delay, &delay) < 0 && errno == EINTR) {}
    atomic_store(&polling, 1);
    // Let one short DMA finish. A stuck transfer loses its reservation after
    // 4 ms. The monitor then polls regardless and keeps the original deadlines.
    int64_t begin = now_ns();
    while (atomic_load(&copying)) {
      int64_t now = now_ns();
      if (now <= 0 || now < begin || now-begin >= 4000000) break;
      pause_briefly();
    }
    if (atomic_load(&running)) poll_supply();
    atomic_store(&polling, 0);
  }
  return NULL;
}

int chestnut_start(libusb_device_handle *dev, const char *path, const char *bus_path, int watts) {
  if (!dev || !path || !bus_path || bus >= 0 || (watts != 120 && watts != 150 && watts != 180)) return -1;
  int n = snprintf(trip_path, sizeof(trip_path), "%s", path);
  if (n <= 0 || (size_t)n >= sizeof(trip_path)) return -1;
  bus = open(bus_path, O_RDWR | O_CREAT | O_CLOEXEC | O_NOFOLLOW, 0666);
  if (bus < 0) return -1;
  budget = watts * 700000;
  handle = dev;
  stamp = 0;
  poll_supply();
  atomic_store(&running, 1);
  if (pthread_create(&thread, NULL, monitor, NULL)) stop_worker("thread startup", 0);
  return 0;
}

int64_t chestnut_latest(int *mv, int *ma) {
  pthread_mutex_lock(&lock);
  int64_t result = stamp;
  *mv = voltage;
  *ma = current;
  pthread_mutex_unlock(&lock);
  return result;
}

void chestnut_stop(void) {
  if (atomic_exchange(&running, 0)) {
    pthread_join(thread, NULL);
    close(bus);
    bus = -1;
  }
}
