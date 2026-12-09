//! Exclusão mútua assíncrona mínima, sem `tokio` direto: serializa o "ler e regravar" das configurações do assistente
//! (`PUT /v1/assistant/settings` regrava os três campos de uma vez; dois comandos em voo se sobrescreveriam). Um
//! `std::sync::Mutex` não serve porque a trava atravessa `.await` e o futuro do comando precisa ser `Send`.

use std::collections::VecDeque;
use std::future::Future;
use std::pin::Pin;
use std::sync::Mutex;
use std::task::{Context, Poll, Waker};

#[derive(Default)]
struct LockState {
    locked: bool,
    waiters: VecDeque<Waker>,
}

#[derive(Default)]
pub struct AsyncLock {
    state: Mutex<LockState>,
}

/// Trava mantida; ao sair de escopo libera e acorda quem espera.
pub struct AsyncGuard<'a>(&'a AsyncLock);

pub struct Acquire<'a>(&'a AsyncLock);

impl AsyncLock {
    pub const fn new() -> Self {
        Self {
            state: Mutex::new(LockState {
                locked: false,
                waiters: VecDeque::new(),
            }),
        }
    }

    pub fn lock(&self) -> Acquire<'_> {
        Acquire(self)
    }

    fn state(&self) -> std::sync::MutexGuard<'_, LockState> {
        self.state.lock().unwrap_or_else(|e| e.into_inner())
    }
}

impl<'a> Future for Acquire<'a> {
    type Output = AsyncGuard<'a>;

    fn poll(self: Pin<&mut Self>, cx: &mut Context<'_>) -> Poll<Self::Output> {
        let mut state = self.0.state();
        if state.locked {
            state.waiters.push_back(cx.waker().clone());
            Poll::Pending
        } else {
            state.locked = true;
            Poll::Ready(AsyncGuard(self.0))
        }
    }
}

impl Drop for AsyncGuard<'_> {
    fn drop(&mut self) {
        let waiters: Vec<Waker> = {
            let mut state = self.0.state();
            state.locked = false;
            state.waiters.drain(..).collect()
        };
        // Acorda todos: quem perdeu a corrida volta à fila; um futuro de espera descartado não perde o acordar dos outros.
        for waker in waiters {
            waker.wake();
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::test_http::run;
    use std::sync::atomic::{AtomicUsize, Ordering};
    use std::sync::Arc;

    #[test]
    fn critical_sections_never_overlap() {
        static LOCK: AsyncLock = AsyncLock::new();
        let inside = Arc::new(AtomicUsize::new(0));
        let overlaps = Arc::new(AtomicUsize::new(0));
        let tasks: Vec<_> = (0..8)
            .map(|_| {
                let (inside, overlaps) = (Arc::clone(&inside), Arc::clone(&overlaps));
                tauri::async_runtime::spawn(async move {
                    let _guard = LOCK.lock().await;
                    if inside.fetch_add(1, Ordering::SeqCst) != 0 {
                        overlaps.fetch_add(1, Ordering::SeqCst);
                    }
                    std::thread::sleep(std::time::Duration::from_millis(5));
                    inside.fetch_sub(1, Ordering::SeqCst);
                })
            })
            .collect();
        for task in tasks {
            run(task).unwrap();
        }
        assert_eq!(overlaps.load(Ordering::SeqCst), 0);
    }

    #[test]
    fn a_dropped_waiter_does_not_block_the_next_one() {
        let lock = AsyncLock::new();
        run(async {
            let held = lock.lock().await;
            // Um segundo pedido que chegou a se registrar como espera e foi descartado sem ser concluído.
            {
                let mut abandoned = lock.lock();
                let mut cx = Context::from_waker(Waker::noop());
                assert!(Pin::new(&mut abandoned).poll(&mut cx).is_pending());
            } // descartada aqui, com o waker registrado
            drop(held);
            let _again = lock.lock().await;
        });
    }
}
