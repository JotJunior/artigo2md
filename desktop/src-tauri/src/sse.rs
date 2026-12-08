//! Leitor genérico de `text/event-stream` (feature `desktop-chat`, tarefa 2.3; research Decision 2 e Decision 12 F5).
//!
//! Duas peças, sem conhecer nenhum evento de negócio:
//!
//! - [`FrameSplitter`]: divisor incremental de quadros. Recebe os bytes de cada `chunk()` e devolve os quadros
//!   completos como [`RawFrame`] (`event:` e `data:` em texto), guardando o resto para o próximo pedaço. Comentários
//!   (`: keep-alive`), campos desconhecidos (`id:`, `retry:`) e quadros com UTF-8 inválido são ignorados sem encerrar
//!   o fluxo. Um quadro acima do teto de bytes encerra o fluxo ([`FrameTooLarge`]); o contador zera a cada quadro.
//!   O que o divisor retém entre pedaços é sempre no máximo um quadro, então o teto do quadro é também o teto do
//!   buffer (research Decision 18: não há um segundo limite de buffer).
//! - [`read_frames`]: laço de leitura da resposta HTTP. Termina em [`SseEnd`]: fim normal, conexão cortada, leitura
//!   parada (`read_timeout` do cliente), prazo absoluto vencido, quadro grande demais ou consumidor que parou.
//!
//! O mapeamento de quadros para eventos (`LiveEvent` do monitor, `ChatEvent` do assistente) fica em quem usa.

use std::time::Instant;

use reqwest::Response;

/// Um quadro passou do teto de bytes: o fluxo deve terminar.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct FrameTooLarge;

/// Um quadro SSE fechado por linha em branco. Os dois campos podem faltar; quem interpreta decide o que exige.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct RawFrame {
    pub event: Option<String>,
    /// Linhas `data:` juntadas por `\n`, como manda o formato SSE.
    pub data: Option<String>,
}

/// Divisor incremental de quadros SSE. Depois de `FrameTooLarge` não deve mais ser alimentado.
#[derive(Debug)]
pub struct FrameSplitter {
    max_frame_bytes: usize,
    /// Bytes da linha corrente ainda sem `\n`.
    line: Vec<u8>,
    /// Bytes consumidos desde o último quadro fechado (inclui o que ainda não virou linha).
    frame_bytes: usize,
    event: Option<String>,
    data: Option<String>,
    /// Alguma linha do quadro não era UTF-8 válido: o quadro será descartado.
    invalid: bool,
}

impl FrameSplitter {
    pub fn new(max_frame_bytes: usize) -> Self {
        Self {
            max_frame_bytes,
            line: Vec::new(),
            frame_bytes: 0,
            event: None,
            data: None,
            invalid: false,
        }
    }

    /// Alimenta o divisor e devolve os quadros completos, na ordem de chegada.
    pub fn feed(&mut self, chunk: &[u8]) -> Result<Vec<RawFrame>, FrameTooLarge> {
        let mut out = Vec::new();
        for &byte in chunk {
            self.frame_bytes += 1;
            if self.frame_bytes > self.max_frame_bytes {
                return Err(FrameTooLarge);
            }
            if byte == b'\n' {
                self.end_line(&mut out);
            } else {
                self.line.push(byte);
            }
        }
        Ok(out)
    }

    /// Fecha a linha corrente: linha vazia termina o quadro; as demais atualizam `event`/`data`.
    fn end_line(&mut self, out: &mut Vec<RawFrame>) {
        let mut raw = std::mem::take(&mut self.line);
        if raw.last() == Some(&b'\r') {
            raw.pop();
        }
        if raw.is_empty() {
            self.finish_frame(out);
            return;
        }
        let Ok(text) = String::from_utf8(raw) else {
            self.invalid = true;
            return;
        };
        if text.starts_with(':') {
            return; // comentário (o `: keep-alive`)
        }
        let (field, value) = match text.split_once(':') {
            Some((field, value)) => (field, value.strip_prefix(' ').unwrap_or(value)),
            None => (text.as_str(), ""),
        };
        match field {
            "event" => self.event = Some(value.to_string()),
            "data" => match self.data.as_mut() {
                Some(acc) => {
                    acc.push('\n');
                    acc.push_str(value);
                }
                None => self.data = Some(value.to_string()),
            },
            _ => {} // `id:`, `retry:` e outros campos não são usados pela API
        }
    }

    /// Linha em branco: entrega o quadro acumulado (se houver campo) e zera o estado do quadro.
    fn finish_frame(&mut self, out: &mut Vec<RawFrame>) {
        let event = self.event.take();
        let data = self.data.take();
        let invalid = std::mem::take(&mut self.invalid);
        self.frame_bytes = 0;
        if invalid || (event.is_none() && data.is_none()) {
            return;
        }
        out.push(RawFrame { event, data });
    }
}

/// Como a leitura de um fluxo terminou.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum SseEnd {
    /// O servidor fechou o corpo (fim normal do fluxo).
    Closed,
    /// A conexão caiu no meio (erro de leitura que não é tempo).
    ConnectionLost,
    /// Silêncio acima do `read_timeout` do cliente (nem `: keep-alive` chegou).
    ReadTimeout,
    /// O prazo absoluto passou (fluxo que só envia `: keep-alive`).
    DeadlineExceeded,
    /// Um quadro passou do teto de bytes.
    FrameTooLarge,
    /// O consumidor pediu para parar (`on_frames` devolveu `false`).
    Stopped,
}

/// Lê o corpo da resposta até acabar, entregando a `on_frames` os quadros de cada pedaço (só quando há algum).
/// `deadline_at` é o instante do prazo absoluto: quem abre o pedido põe o mesmo prazo como timeout total da requisição,
/// então um erro de tempo depois de `deadline_at` é `DeadlineExceeded`, e antes dele é `ReadTimeout`.
pub async fn read_frames(
    mut response: Response,
    max_frame_bytes: usize,
    deadline_at: Instant,
    mut on_frames: impl FnMut(Vec<RawFrame>) -> bool,
) -> SseEnd {
    let mut splitter = FrameSplitter::new(max_frame_bytes);
    loop {
        match response.chunk().await {
            Ok(Some(bytes)) => match splitter.feed(&bytes) {
                Ok(frames) => {
                    if !frames.is_empty() && !on_frames(frames) {
                        return SseEnd::Stopped;
                    }
                    if Instant::now() >= deadline_at {
                        return SseEnd::DeadlineExceeded;
                    }
                }
                Err(FrameTooLarge) => return SseEnd::FrameTooLarge,
            },
            Ok(None) => return SseEnd::Closed,
            Err(e) if e.is_timeout() => {
                return if Instant::now() >= deadline_at {
                    SseEnd::DeadlineExceeded
                } else {
                    SseEnd::ReadTimeout
                };
            }
            Err(_) => return SseEnd::ConnectionLost,
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    const CAP: usize = 4096;

    fn feed(splitter: &mut FrameSplitter, bytes: &[u8]) -> Vec<RawFrame> {
        splitter.feed(bytes).unwrap()
    }

    fn frame(event: &str, data: &str) -> RawFrame {
        RawFrame {
            event: Some(event.to_string()),
            data: Some(data.to_string()),
        }
    }

    #[test]
    fn splits_a_frame_at_every_chunk_boundary() {
        let bytes = b"event: text_delta\ndata: {\"text\":\"ol\xc3\xa1\"}\n\n";
        for cut in 1..bytes.len() {
            let mut splitter = FrameSplitter::new(CAP);
            assert!(feed(&mut splitter, &bytes[..cut]).is_empty(), "corte {cut}");
            let rest = feed(&mut splitter, &bytes[cut..]);
            assert_eq!(
                rest,
                [frame("text_delta", "{\"text\":\"olá\"}")],
                "corte {cut}"
            );
        }
    }

    #[test]
    fn comments_unknown_fields_and_empty_frames_yield_nothing() {
        let mut splitter = FrameSplitter::new(CAP);
        assert!(feed(&mut splitter, b": keep-alive\n\n").is_empty());
        assert!(feed(&mut splitter, b"id: 7\nretry: 100\n\n").is_empty());
        assert!(feed(&mut splitter, b"\n\n\n").is_empty());
        let frames = feed(&mut splitter, b": keep-alive\n\nevent: x\ndata: {}\n\n");
        assert_eq!(frames, [frame("x", "{}")]);
    }

    #[test]
    fn crlf_multiple_data_lines_and_partial_fields() {
        let mut splitter = FrameSplitter::new(CAP);
        let frames = feed(
            &mut splitter,
            b"event: a\r\ndata: um\r\ndata: dois\r\n\r\ndata: so-dados\n\nevent: so-evento\n\n",
        );
        assert_eq!(
            frames,
            [
                frame("a", "um\ndois"),
                RawFrame {
                    event: None,
                    data: Some("so-dados".into())
                },
                RawFrame {
                    event: Some("so-evento".into()),
                    data: None
                },
            ]
        );
    }

    #[test]
    fn invalid_utf8_drops_only_that_frame() {
        let mut splitter = FrameSplitter::new(CAP);
        let frames = feed(
            &mut splitter,
            b"event: a\ndata: \xff\n\nevent: b\ndata: ok\n\n",
        );
        assert_eq!(frames, [frame("b", "ok")]);
    }

    #[test]
    fn frame_without_end_over_the_cap_is_too_large() {
        let mut splitter = FrameSplitter::new(CAP);
        let mut bytes = b"event: a\ndata: ".to_vec();
        bytes.extend(std::iter::repeat_n(b'x', CAP));
        assert_eq!(splitter.feed(&bytes), Err(FrameTooLarge));
    }

    #[test]
    fn cap_counts_across_chunks_and_resets_between_frames() {
        let mut splitter = FrameSplitter::new(CAP);
        let small = b"event: a\ndata: 0123456789\n\n";
        for _ in 0..(3 * CAP / small.len()) {
            assert_eq!(feed(&mut splitter, small).len(), 1);
        }
        let mut result = Ok(Vec::new());
        for piece in vec![b'y'; 2 * CAP].chunks(64) {
            result = splitter.feed(piece);
            if result.is_err() {
                break;
            }
        }
        assert_eq!(result, Err(FrameTooLarge));
    }

    #[test]
    fn frame_exactly_at_the_cap_is_accepted() {
        let mut splitter = FrameSplitter::new(CAP);
        let head = b"event: a\ndata: ";
        let tail = b"\n\n";
        let mut bytes = head.to_vec();
        bytes.extend(std::iter::repeat_n(b'z', CAP - head.len() - tail.len()));
        bytes.extend(tail);
        assert_eq!(bytes.len(), CAP);
        assert_eq!(feed(&mut splitter, &bytes).len(), 1);
    }

    #[test]
    fn retained_bytes_never_exceed_one_frame_cap() {
        // Muitas linhas sem quadro fechado acumulam no contador do quadro, não num buffer separado.
        let mut splitter = FrameSplitter::new(CAP);
        let mut result = Ok(Vec::new());
        for _ in 0..(2 * CAP) {
            result = splitter.feed(b"data: x\n");
            if result.is_err() {
                break;
            }
        }
        assert_eq!(result, Err(FrameTooLarge));
    }
}
