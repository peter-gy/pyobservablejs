use deno_core::v8;
use std::{
    collections::VecDeque,
    sync::{
        Arc, Condvar, Mutex, PoisonError,
        atomic::{AtomicBool, Ordering},
    },
    time::{Duration, Instant},
};
use tokio::sync::Notify;

use crate::engine::Error;

const TERMINATE_INTERVAL: Duration = Duration::from_millis(10);
const LOG_LINES: usize = 32;

/// Observes and stops one isolate from other threads.
pub struct Control {
    pub memory_bytes: usize,
    pub shutdown: Notify,
    pub isolate: Mutex<Option<v8::IsolateHandle>>,
    stopping: AtomicBool,
    done: (Mutex<bool>, Condvar),
    logs: Mutex<VecDeque<String>>,
}

impl Control {
    pub fn new(memory_bytes: usize) -> Arc<Self> {
        Arc::new(Self {
            memory_bytes,
            shutdown: Notify::new(),
            isolate: Mutex::new(None),
            stopping: AtomicBool::new(false),
            done: (Mutex::new(false), Condvar::new()),
            logs: Mutex::new(VecDeque::with_capacity(LOG_LINES)),
        })
    }

    /// Record that the thread left its isolate.
    pub fn finish(&self) {
        *self.isolate.lock().unwrap_or_else(PoisonError::into_inner) = None;
        self.stopping.store(true, Ordering::Release);
        let (lock, condition) = &self.done;
        *lock.lock().unwrap_or_else(PoisonError::into_inner) = true;
        condition.notify_all();
    }

    pub fn stop(&self) -> Result<(), Error> {
        self.stopping.store(true, Ordering::Release);
        // Signal the shutdown before terminating, so the thread leaves its event
        // loop instead of polling a module that termination interrupted, which
        // deno_core reports as a stall.
        self.shutdown.notify_one();
        self.terminate()
    }

    fn terminate(&self) -> Result<(), Error> {
        if let Some(handle) = self.isolate.lock()?.as_ref() {
            handle.terminate_execution();
        }
        Ok(())
    }

    /// Stop the isolate and wait until its thread leaves it. V8 drops a
    /// termination that lands between two tasks, so a loop in the next task needs
    /// another one.
    pub fn stop_and_wait(&self, limit: Duration) -> Result<bool, Error> {
        self.stop()?;
        let deadline = Instant::now() + limit;
        while !self.wait_finished(TERMINATE_INTERVAL)? {
            if Instant::now() >= deadline {
                return Ok(false);
            }
            self.terminate()?;
        }
        Ok(true)
    }

    pub fn wait_finished(&self, duration: Duration) -> Result<bool, Error> {
        let (lock, condition) = &self.done;
        let done = lock.lock()?;
        if *done {
            return Ok(true);
        }
        Ok(*condition.wait_timeout(done, duration)?.0)
    }

    pub fn closed(&self) -> bool {
        self.stopping.load(Ordering::Acquire)
    }

    pub fn log(&self, message: &str) {
        let mut logs = self.logs.lock().unwrap_or_else(PoisonError::into_inner);
        if logs.len() == LOG_LINES {
            logs.pop_front();
        }
        logs.push_back(message.to_owned());
    }

    pub fn recent_logs(&self) -> String {
        let logs = self.logs.lock().unwrap_or_else(PoisonError::into_inner);
        logs.iter()
            .map(String::as_str)
            .collect::<Vec<_>>()
            .join("\n")
    }
}
