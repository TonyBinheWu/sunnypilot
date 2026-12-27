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
#include <sys/stat.h>
#include <sys/inotify.h>
#include <stdlib.h>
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

static pthread_mutex_t mutex;
// Timestamps are diagnostics only. The timer must never wait on the USB thread.
static _Atomic int64_t transfer_start, transfer_end, unlocked, checked;
static _Atomic int64_t wake_peak, lock_peak, ep0_peak, unlock_peak, latch_peak, commit_peak;
static _Atomic int64_t sample_cpu;
static clockid_t sampler_clock;
// Only the monitor writes this snapshot, after all electrical and timing checks.
// Readers never take the deadline mutex or wait for an in-progress transfer.
static _Atomic uint64_t sequence;
static struct {
  _Atomic int64_t stamp;
  _Atomic int mv, ma;
} published[2];
static pthread_cond_t changed, wake_monitor, sampled;
static int early, sampling;
static int64_t upload_poll_until;
static int64_t sample_started, upload_started, upload_commit;
static int64_t stamp, deadline;
static int lock_fd;
static void *bridge;
static transfer_fn transfer;
static int last_mv;  // diagnostics of the sampling thread only
static int min_mv, cutoff_uw, timeout_ms, gap_ms;
static const char *trip_path;

static int64_t read_ns(clockid_t clock) {
  struct timespec ts;
  if (clock_gettime(clock, &ts) != 0) return -1;
  return (int64_t)ts.tv_sec * 1000000000 + ts.tv_nsec;
}

static int64_t now_ns(void) { return read_ns(CLOCK_MONOTONIC); }

// access() can allocate temporary credentials on Linux. Keep the lookup
// on the original absolute path, without following even dangling symlinks.
// Only an absent entry is acceptable. The worker never removes the marker.
static int latch_clear(void) {
  struct stat info;
  return trip_path && lstat(trip_path, &info) == -1 && errno == ENOENT;
}

// A negative lookup in /dev/shm may sleep behind unrelated directory writers.
// Arm the directory watch BEFORE checking absence, so a concurrent creation
// cannot fall between setup and the first sample. Each thread gets its own
// queue. Neither can consume a trip that the other has not yet observed.
struct latch_watch { int fd, id; };
static struct latch_watch sampler_watch, reader_watch;
static const char *trip_name;

static int watch_latch(struct latch_watch *watch) {
  char *parent = strdup(trip_path);
  if (!parent) return -1;
  char *slash = strrchr(parent, '/');
  trip_name = slash ? trip_path + (slash - parent) + 1 : trip_path;
  if (slash) *slash = 0;
  watch->fd = inotify_init1(IN_NONBLOCK | IN_CLOEXEC);
  if (watch->fd >= 0) {
    watch->id = inotify_add_watch(watch->fd, !slash ? "." : slash == parent ? "/" : parent,
                                 IN_ONLYDIR | IN_DONT_FOLLOW | IN_CREATE | IN_MOVED_TO | IN_MOVED_FROM |
                                 IN_DELETE | IN_ATTRIB | IN_MOVE_SELF | IN_DELETE_SELF);
  }
  free(parent);
  if (watch->fd < 0) return -1;
  if (watch->id < 0 || !*trip_name || !latch_clear()) {
    close(watch->fd);
    return -1;
  }
  return 0;
}

static const char *check_events(const struct latch_watch *watch, int batches) {
  _Alignas(struct inotify_event) char buf[4096];
  for (int batch = 0; batch < batches; ++batch) {
    ssize_t n = read(watch->fd, buf, sizeof(buf));
    if (n < 0 && errno == EAGAIN) return NULL;
    if (n <= 0) return "latch watch";
    for (size_t pos = 0; pos < (size_t)n;) {
      size_t left = (size_t)n - pos;
      if (left < sizeof(struct inotify_event)) return "latch watch";
      const struct inotify_event *ev = (const struct inotify_event *)(buf + pos);
      // Self events, unmount, watch loss, overflow and malformed records
      // cannot establish absence. Even a transient trip is terminal.
      if (ev->wd != watch->id || ev->mask & (IN_IGNORED | IN_UNMOUNT | IN_Q_OVERFLOW | IN_MOVE_SELF | IN_DELETE_SELF) ||
          !ev->len || ev->len > left - sizeof(*ev) || ev->len % _Alignof(struct inotify_event) ||
          !memchr(ev->name, 0, ev->len)) return "latch watch";
      if (!strcmp(ev->name, trip_name)) return "latched";
      pos += sizeof(*ev) + ev->len;
    }
  }
  return "latch watch";  // backlog, never assume the unread tail is safe
}

static void stop_worker(const char *reason, int64_t elapsed) {
  // Save timing before latch creation and logging can add filesystem delays.
  int snapshot = !strcmp(reason, "deadline overrun") || !strcmp(reason, "pre-upload timeout");
  int64_t now = now_ns(), done = transfer_end, begin = transfer_start, release = unlocked, lookup = checked;
  int64_t cpu_start = sample_cpu, cpu_end = snapshot && sampling && cpu_start > 0 ? read_ns(sampler_clock) : -1;
  // Latch first, never overwrite an earlier trip. The parent may see EOF
  // before waitpid reports the exit status. Bind the evidence to this worker.
  int fd = open(trip_path, O_CREAT | O_EXCL | O_WRONLY | O_CLOEXEC | O_NOFOLLOW | O_NONBLOCK, 0600);
  if (fd >= 0) {
    char detail[64];
    int size = snprintf(detail, sizeof(detail), "%ld:%s", (long)getpid(), reason);
    if (size > 0 && (size_t)size < sizeof(detail)) {
      ssize_t written = write(fd, detail, size);
      (void)written;  // Best effort. An empty latch still stops the worker.
    }
    close(fd);
  }
  if (!strcmp(reason, "pre-upload timeout")) {
    // The upload waiter holds mutex here. Preserve the first publication even if the
    // waiter was descheduled through another periodic poll. No additional USB reads.
    dprintf(2, "Chestnut upload: phase=%s published_us=%lld wake_after_publish_us=%lld\n",
            upload_commit ? "waiter" : sampling ? "sampling" : "not-started",
            upload_commit ? (long long)((upload_commit - upload_started) / 1000) : -1LL,
            upload_commit ? (long long)((now - upload_commit) / 1000) : -1LL);
  }
  if (snapshot) {
    // These callers hold mutex. -1 means the stage has not yet started.
    dprintf(2, "Chestnut watchdog: %s (%lld us) sampling=%d poll_after_upload_us=%lld lock_us=%lld ep0_us=%lld returned=%d unlocked=%d checked=%d unlock_us=%lld latch_us=%lld commit_us=%lld cpu_us=%lld\n",
            reason, (long long)(elapsed / 1000), sampling,
            sampling && upload_started ? (long long)((sample_started - upload_started) / 1000) : -1LL,
            sampling ? (long long)(((begin ? begin : now) - sample_started) / 1000) : -1LL,
            sampling && begin ? (long long)(((done ? done : now) - begin) / 1000) : -1LL, sampling && done != 0,
            sampling && release != 0, sampling && lookup != 0,
            sampling && done ? (long long)(((release ? release : now) - done) / 1000) : -1LL,
            sampling && release ? (long long)(((lookup ? lookup : now) - release) / 1000) : -1LL,
            sampling && lookup ? (long long)((now - lookup) / 1000) : -1LL,
            cpu_start > 0 && cpu_end >= cpu_start ? (long long)((cpu_end - cpu_start) / 1000) : -1LL);
  } else if (!strcmp(reason, "bridge voltage") || !strcmp(reason, "high voltage")) {
    dprintf(2, "Chestnut watchdog: %s (%lld us) %d mV\n", reason, (long long)(elapsed / 1000), last_mv);
  } else {
    dprintf(2, "Chestnut watchdog: %s (%lld us)\n", reason, (long long)(elapsed / 1000));
  }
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
  CPU_SET(3, &cores);
  struct sched_param param = {.sched_priority = priority};
  if (pthread_setaffinity_np(pthread_self(), sizeof(cores), &cores) ||
      pthread_setschedparam(pthread_self(), SCHED_RR, &param)) stop_worker("watchdog scheduling", 0);
}

static void arm(int64_t start, int64_t until) {
  pthread_mutex_lock(&mutex);
  deadline = until;
  sampling = 1;
  sample_started = start;
  sample_cpu = read_ns(CLOCK_THREAD_CPUTIME_ID);
  transfer_start = transfer_end = unlocked = checked = 0;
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
    if (now < 0 || now >= deadline) {
      stop_worker(sampling ? "deadline overrun" : "sample gap", now - deadline);
    }
    struct timespec until = {deadline / 1000000000, deadline % 1000000000};
    int rc = pthread_cond_timedwait(&changed, &mutex, &until);
    if (rc && rc != ETIMEDOUT) stop_worker("clock failure", rc);
  }
  return NULL;
}

// Return a reason even when the transfer was successful but too late.
static const char *poll_bridge(int64_t *elapsed) {
  unsigned char data[8] = {0};
  int64_t start = now_ns();
  if (start < 0 || (stamp && start - stamp >= gap_ms * 1000000LL)) return "sample gap";
  int64_t limit = start + timeout_ms * 1000000LL;
  if (stamp && stamp + gap_ms * 1000000LL < limit) limit = stamp + gap_ms * 1000000LL;
  arm(start, limit);
  // Bulk transfers briefly own the same bus. Allow at most 1 ms of the
  // already armed sample budget for contention. Never spin at RT priority,
  // block in flock, extend the deadline, or reuse the previous measurement.
  int64_t lock_limit = limit;
  while (flock(lock_fd, LOCK_EX | LOCK_NB)) {
    if (errno != EWOULDBLOCK && errno != EINTR) return "bus lock";
    if (start + 1000000LL < lock_limit) lock_limit = start + 1000000LL;
    int64_t now = now_ns();
    *elapsed = now - start;
    if (now < start || now + 50000LL >= lock_limit) return "bus busy";
    struct timespec pause = {0, 50000};
    int rc = clock_nanosleep(CLOCK_MONOTONIC, 0, &pause, NULL);
    if (rc && rc != EINTR) return "clock failure";
    now = now_ns();
    *elapsed = now - start;
    if (now < start || now >= lock_limit) return "bus busy";
  }
  int64_t acquired = now_ns();
  if (acquired < start || acquired >= lock_limit) {
    *elapsed = acquired - start;
    if (flock(lock_fd, LOCK_UN)) return "bus unlock";
    return acquired < start || acquired >= limit ? "late sample" : "bus busy";
  }
  transfer_start = acquired;
  int n = transfer(bridge, 0xc0, 0xc0, 0, 0, data, sizeof(data), timeout_ms);
  int64_t returned = now_ns();
  transfer_end = returned;
  if (flock(lock_fd, LOCK_UN)) return "bus unlock";
  int64_t end = now_ns();
  unlocked = end;
  *elapsed = end - start;
  if (n < 5 || n > 8) return "USB status";
  if (returned < acquired || end < returned || *elapsed >= timeout_ms * 1000000LL) return "late sample";
  if (stamp && (start < stamp || end - stamp >= gap_ms * 1000000LL)) return "sample gap";
  const char *event = check_events(&sampler_watch, 4);
  if (event) return event;
  int64_t lookup = now_ns();
  checked = lookup;
  int mv = data[0] | (data[1] << 8);
  last_mv = mv;
  int ma = (int16_t)(data[2] | (data[3] << 8));
  if (data[4]) return "supply fault";
  if (mv > 16000) return "high voltage";  // never cleared like a low one
  if (mv < min_mv) return "bridge voltage";
  if (ma <= 0) return "bridge current";
  if ((mv < 12000 ? 12000 : mv) * ma >= cutoff_uw) return "input reserve";
  pthread_mutex_lock(&mutex);
  // Include unlock, latch lookup and lock reacquisition in the deadline,
  // even when both watchdog threads wake late.
  int64_t commit = now_ns();
  if (lookup < end || commit < lookup || commit >= limit) stop_worker("deadline overrun", commit - limit);
  if (end - returned > unlock_peak) unlock_peak = end - returned;
  if (lookup - end > latch_peak) latch_peak = lookup - end;
  if (commit - lookup > commit_peak) commit_peak = commit - lookup;
  if (early && start - upload_started > wake_peak) wake_peak = start - upload_started;
  if (acquired - start > lock_peak) lock_peak = acquired - start;
  if (returned - acquired > ep0_peak) ep0_peak = returned - acquired;
  deadline = start + gap_ms * 1000000LL;
  sampling = 0;
  pthread_cond_signal(&changed);
  stamp = start;
  if (early) upload_commit = commit;
  early = 0;
  pthread_cond_broadcast(&sampled);
  uint64_t next = sequence + 1;
  published[next & 1].stamp = start;
  published[next & 1].mv = mv;
  published[next & 1].ma = ma;
  sequence = next;
  pthread_mutex_unlock(&mutex);
  return NULL;
}

static void *monitor(void *unused) {
  (void)unused;
  schedule_watch(8);
  if (pthread_getcpuclockid(pthread_self(), &sampler_clock)) stop_worker("clock failure", 0);
  for (;;) {
    int64_t elapsed = 0;
    const char *reason = poll_bridge(&elapsed);
    if (reason) stop_worker(reason, elapsed);
    // A frame may advance the next poll. It can never postpone a poll or
    // change the independent supervisor's transfer/dead-man deadlines.
    pthread_mutex_lock(&mutex);
    // 20 + 20 ms lined up with ~40 ms AMD readback on a 50 ms frame.
    // Advance two polls to +16 and +32 ms. Let the next frame request a
    // fresh sample before upload rather than polling at +48 ms. Keep the
    // idle period, independent supervisor, sample deadline and gap limit.
    int64_t next = stamp + (stamp < upload_poll_until ? 16000000LL : 20000000LL);
    struct timespec until = {next / 1000000000, next % 1000000000};
    while (!early) {
      int rc = pthread_cond_timedwait(&wake_monitor, &mutex, &until);
      if (rc == ETIMEDOUT) break;
      if (rc) stop_worker("poll clock", rc);
    }
    pthread_mutex_unlock(&mutex);
  }
  return NULL;
}

// Advance EP0 status ahead of a bulk upload. Only the monitor may touch
// the bridge. A poll in progress also satisfies the request on completion.
int chestnut_before_upload(void) {
  pthread_mutex_lock(&mutex);
  int64_t now = now_ns(), previous = stamp;
  if (!previous || now < previous || now - previous >= gap_ms * 1000000LL) stop_worker("stale before upload", 0);
  upload_started = now;
  upload_commit = 0;
  upload_poll_until = now + 25000000LL;
  if (now - previous >= 2000000LL) {
    early = 1;
    pthread_cond_signal(&wake_monitor);
    int64_t end = now + timeout_ms * 1000000LL;
    struct timespec until = {end / 1000000000, end % 1000000000};
    while (stamp == previous) {
      int rc = pthread_cond_timedwait(&sampled, &mutex, &until);
      if (rc == ETIMEDOUT && stamp == previous) stop_worker("pre-upload timeout", now_ns() - now);
      if (rc && rc != ETIMEDOUT) stop_worker("upload clock", rc);
    }
    int64_t ready = now_ns();
    if (ready < now || ready >= end) stop_worker("pre-upload timeout", ready - now);
  }
  pthread_mutex_unlock(&mutex);
  return 1;
}

// Lifetime maxima for the owner only. No USB transactions or logging on the timing path.
void chestnut_peaks(int *wake_us, int *lock_us, int *ep0_us) {
  *wake_us = (int)(wake_peak / 1000);
  *lock_us = (int)(lock_peak / 1000);
  *ep0_us = (int)(ep0_peak / 1000);
}

void chestnut_post_peaks(int *unlock_us, int *latch_us, int *commit_us) {
  *unlock_us = (int)(unlock_peak / 1000);
  *latch_us = (int)(latch_peak / 1000);
  *commit_us = (int)(commit_peak / 1000);
}

int chestnut_latest(int *mv, int *ma) {
  // The writer can be preempted. Never spin on it from a higher-priority model thread.
  for (int i = 0; i < 3; ++i) {
    uint64_t before = sequence;
    int64_t start = published[before & 1].stamp;
    int v = published[before & 1].mv, a = published[before & 1].ma;
    if (before != sequence) continue;
    int64_t now = now_ns();
    *mv = v;
    *ma = a;
    return !start ? 0 : (now >= start && now - start < gap_ms * 1000000LL ? 1 : -1);
  }
  return -1;
}

// Single model caller, independent of the sampler. Keep the event check and
// freshness test together. Permit a bounded burst of unrelated tmpfs events
// after loading weights, still inside the caller's original 5 ms deadline.
static _Atomic int64_t snapshot_enter, snapshot_events, snapshot_done;

int chestnut_checked_latest(int *mv, int *ma) {
  if (!trip_path || reader_watch.id <= 0) return -1;
  snapshot_enter = now_ns();
  const char *event = check_events(&reader_watch, 64);
  if (event) stop_worker(event, 0);
  snapshot_events = now_ns();
  int status = chestnut_latest(mv, ma);
  snapshot_done = now_ns();
  if (snapshot_enter < 0 || snapshot_events < snapshot_enter || snapshot_done < snapshot_events) return -1;
  return status;
}

// Read only after a rejected snapshot. All values are CLOCK_MONOTONIC ns.
void chestnut_snapshot_times(int64_t *enter, int64_t *events, int64_t *done) {
  *enter = snapshot_enter;
  *events = snapshot_events;
  *done = snapshot_done;
}

int chestnut_start(void *handle, transfer_fn fn, const char *bus, const char *trip,
                   int minimum_mv, int limit_uw, int timeout, int gap) {
  if (bridge || !handle || !fn || !bus || !trip || minimum_mv < 11000 ||
      limit_uw <= 0 || limit_uw > 115000000 || timeout <= 0 || timeout > 5 || gap <= 0 || gap > 50) return -1;
  lock_fd = open(bus, O_CREAT | O_RDWR | O_CLOEXEC | O_NOFOLLOW, 0666);
  if (lock_fd < 0) return -1;
  bridge = handle;
  transfer = fn;
  trip_path = strdup(trip);
  if (!trip_path || watch_latch(&sampler_watch)) return -1;
  if (watch_latch(&reader_watch)) {
    close(sampler_watch.fd);
    return -1;
  }
  min_mv = minimum_mv;
  cutoff_uw = limit_uw;
  timeout_ms = timeout;
  gap_ms = gap;
  // A lower-priority snapshot reader or poller must not hold up the
  // deadline thread or a FIFO model worker behind unrelated work.
  pthread_mutexattr_t ma;
  if (pthread_mutexattr_init(&ma) || pthread_mutexattr_setprotocol(&ma, PTHREAD_PRIO_INHERIT) ||
      pthread_mutex_init(&mutex, &ma)) return -1;
  pthread_mutexattr_destroy(&ma);
  pthread_condattr_t attr;
  if (pthread_condattr_init(&attr) || pthread_condattr_setclock(&attr, CLOCK_MONOTONIC) ||
      pthread_cond_init(&wake_monitor, &attr) || pthread_cond_init(&sampled, &attr) ||
      pthread_cond_init(&changed, &attr)) return -1;
  pthread_condattr_destroy(&attr);
  deadline = now_ns() + gap_ms * 1000000LL;
  pthread_t timer, thread;
  if (pthread_create(&timer, NULL, supervise, NULL) || pthread_detach(timer)) return -1;
  if (pthread_create(&thread, NULL, monitor, NULL)) return -1;
  return pthread_detach(thread);
}
