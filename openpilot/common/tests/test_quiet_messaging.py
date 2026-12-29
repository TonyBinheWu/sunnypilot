import signal
import sys
import threading
import time

import pytest

from openpilot.common.quiet_messaging import quiet


def test_result_and_errors_reach_the_caller():
  assert quiet(dict, a=1) == {'a': 1}
  with pytest.raises(ZeroDivisionError):
    quiet(divmod, 1, 0)


@pytest.mark.skipif(sys.platform != 'linux', reason='signals of msgq')
def test_one_thread_takes_the_signals_and_no_other_is_changed():
  masks = [quiet(signal.pthread_sigmask, signal.SIG_BLOCK, []) for _ in range(2)]
  assert all(signal.SIGUSR2 in mask for mask in masks)
  assert quiet(threading.get_ident) == quiet(threading.get_ident) != threading.get_ident()
  assert signal.SIGUSR2 not in signal.pthread_sigmask(signal.SIG_BLOCK, [])


@pytest.mark.skipif(sys.platform != 'linux', reason='signals of msgq')
def test_messages_arrive_without_waking_the_reader(monkeypatch, tmp_path):
  import os
  import resource
  messaging = pytest.importorskip('openpilot.cereal.messaging')
  prefix = f'quiet{os.getpid()}'
  monkeypatch.setenv('OPENPILOT_PREFIX', prefix)
  folder = f'/dev/shm/msgq_{prefix}'
  os.makedirs(folder, exist_ok=True)
  switches = {}
  try:
    pm = messaging.PubMaster(['carState'])
    # The quiet one first: a subscription keeps its place in the queue, and its signals, after it is gone.
    for name, make in (('quiet', quiet), ('plain', lambda f, *a: f(*a))):
      sm = make(messaging.SubMaster, ['carState'])
      sm.update(0)
      done = threading.Event()

      def publish(done=done):
        for i in range(100):
          message = messaging.new_message('carState')
          message.carState.vEgo = float(i)
          pm.send('carState', message)
          time.sleep(.002)
        done.set()
      thread = threading.Thread(target=publish)
      before = resource.getrusage(resource.RUSAGE_THREAD).ru_nvcsw
      thread.start()
      time.sleep(.5)
      switches[name] = resource.getrusage(resource.RUSAGE_THREAD).ru_nvcsw - before
      thread.join()
      sm.update(0)
      assert done.is_set() and sm.updated['carState'] and sm['carState'].vEgo == 99.
  finally:
    import shutil
    shutil.rmtree(folder, ignore_errors=True)
  assert switches['quiet'] < 10 < switches['plain']
