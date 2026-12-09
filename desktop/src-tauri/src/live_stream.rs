//! Parser de quadros SSE do fluxo `GET /v1/projects/{project_id}/events` (research Decision 1; data-model §LiveEvent).
//!
//! Formato real emitido pela API (`src/artigo2md/api/live.py`): `event: <nome>\ndata: <json numa linha>\n\n` e o
//! comentário `: keep-alive\n\n` a cada 15 s. O parser é incremental: recebe os bytes de cada `chunk()` da resposta e
//! devolve os eventos dos quadros que ficaram completos, guardando o resto para o próximo pedaço. Quadro com `event`
//! desconhecido, sem `data`, com `data` que não é JSON do formato esperado ou sem `job_id`/`document_id` inteiros é
//! descartado sem encerrar o fluxo (FR-031). Um quadro acima de 1 MiB encerra o fluxo (`FrameTooLarge`).

use crate::processing_model::{LiveBatch, LiveItem};
use crate::processing_types::{LiveEvent, LiveJobState, LiveProgress, LiveWarning};
pub use crate::sse::FrameTooLarge;
use crate::sse::{FrameSplitter, RawFrame};

/// Teto de um quadro SSE [PROPOSTA] (plan.md, tabela de Limites): memória limitada.
pub const MAX_FRAME_BYTES: usize = 1024 * 1024;

/// Parser incremental de quadros SSE do monitor: a divisão de quadros é do [`FrameSplitter`] genérico (`sse.rs`) e
/// aqui só o mapeamento para `LiveEvent`. Depois de `FrameTooLarge` o parser não deve mais ser alimentado.
#[derive(Debug)]
pub struct FrameParser {
    splitter: FrameSplitter,
}

impl Default for FrameParser {
    fn default() -> Self {
        Self::new()
    }
}

impl FrameParser {
    pub fn new() -> Self {
        Self {
            splitter: FrameSplitter::new(MAX_FRAME_BYTES),
        }
    }

    /// Alimenta o parser com um pedaço de bytes e devolve os eventos dos quadros completos, na ordem de chegada.
    pub fn feed(&mut self, chunk: &[u8]) -> Result<Vec<LiveEvent>, FrameTooLarge> {
        Ok(self
            .splitter
            .feed(chunk)?
            .into_iter()
            .filter_map(|frame| match frame {
                RawFrame {
                    event: Some(event),
                    data: Some(data),
                } => parse_frame(&event, &data),
                _ => None, // quadro sem `event` ou sem `data` é descartado (FR-031)
            })
            .collect())
    }
}

/// Interpreta um quadro; `None` descarta (nome desconhecido, não-JSON, ids ausentes ou não inteiros). O `data` tem de
/// ser um objeto JSON: o serde aceitaria um array como "struct em sequência" (`[1,2]` viraria ids 1 e 2).
fn parse_frame(event: &str, data: &str) -> Option<LiveEvent> {
    let value: serde_json::Value = serde_json::from_str(data).ok()?;
    if !value.is_object() {
        return None;
    }
    match event {
        "progress" => serde_json::from_value::<LiveProgress>(value)
            .ok()
            .map(LiveEvent::Progress),
        "job_state" => serde_json::from_value::<LiveJobState>(value)
            .ok()
            .map(LiveEvent::JobState),
        "warning" => serde_json::from_value::<LiveWarning>(value)
            .ok()
            .map(LiveEvent::Warning),
        _ => None,
    }
}

/// Agrupa os eventos de um pedaço num lote marcado com projeto e geração; `None` se não houve evento (nada a enviar).
pub fn into_batch(project_id: u64, generation: u64, events: Vec<LiveEvent>) -> Option<LiveBatch> {
    if events.is_empty() {
        return None;
    }
    Some(LiveBatch {
        project_id,
        generation,
        events: events.into_iter().map(LiveItem::from).collect(),
    })
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::processing_model::LiveKind;
    use crate::test_sse;

    fn feed_all(parser: &mut FrameParser, bytes: &[u8]) -> Vec<LiveEvent> {
        parser.feed(bytes).unwrap()
    }

    #[test]
    fn whole_frame_in_one_chunk() {
        let mut parser = FrameParser::new();
        let events = feed_all(&mut parser, &test_sse::progress(7, 3, 1, "Convertendo."));
        assert_eq!(events.len(), 1);
        match &events[0] {
            LiveEvent::Progress(p) => {
                assert_eq!((p.job_id, p.document_id, p.attempt), (7, 3, Some(1)));
                assert_eq!(p.message, "Convertendo.");
            }
            other => panic!("esperava progress, veio {other:?}"),
        }
    }

    #[test]
    fn frame_split_across_chunks_at_every_offset() {
        let bytes = test_sse::job_state(9, 4, None, "running", "Job iniciado.");
        for cut in 1..bytes.len() {
            let mut parser = FrameParser::new();
            let first = feed_all(&mut parser, &bytes[..cut]);
            assert!(first.is_empty(), "corte {cut}: quadro incompleto não sai");
            let second = feed_all(&mut parser, &bytes[cut..]);
            assert_eq!(second.len(), 1, "corte {cut}");
            match &second[0] {
                LiveEvent::JobState(s) => {
                    assert_eq!((s.job_id, s.document_id, s.attempt), (9, 4, None));
                    assert_eq!(s.status, "running");
                }
                other => panic!("esperava job_state, veio {other:?}"),
            }
        }
    }

    #[test]
    fn keep_alive_comment_yields_nothing_and_keeps_stream() {
        let mut parser = FrameParser::new();
        assert!(feed_all(&mut parser, &test_sse::keep_alive()).is_empty());
        let events = feed_all(&mut parser, &test_sse::warning(1, 2, 1, "Tabela perdida."));
        assert_eq!(events.len(), 1);
        assert!(matches!(&events[0], LiveEvent::Warning(w) if w.message == "Tabela perdida."));
    }

    #[test]
    fn malformed_frames_are_dropped_without_ending_the_stream() {
        let mut parser = FrameParser::new();
        let mut bytes = test_sse::malformed(); // data que não é JSON
        bytes.extend(b"event: desconhecido\ndata: {\"job_id\":1,\"document_id\":1}\n\n");
        bytes.extend(b"event: progress\n\n"); // sem data
        bytes.extend(b"data: {\"job_id\":1,\"document_id\":1}\n\n"); // sem event
        bytes.extend(b"event: progress\ndata: {\"document_id\":1}\n\n"); // sem job_id
        bytes.extend(b"event: progress\ndata: {\"job_id\":\"1\",\"document_id\":1}\n\n"); // id texto
        bytes.extend(b"event: progress\ndata: {\"job_id\":1.5,\"document_id\":1}\n\n"); // id fracionário
        bytes.extend(b"event: progress\ndata: [1,2]\n\n"); // JSON de outro formato
        bytes.extend(b"event: progress\ndata: {\"job_id\":1,\"document_id\":1}\xff\n\n"); // UTF-8 inválido
        bytes.extend(test_sse::progress(5, 6, 2, "Depois do lixo."));
        let events = feed_all(&mut parser, &bytes);
        assert_eq!(events.len(), 1, "só o último quadro é válido: {events:?}");
        assert!(
            matches!(&events[0], LiveEvent::Progress(p) if p.job_id == 5 && p.document_id == 6)
        );
    }

    #[test]
    fn several_frames_in_one_chunk_keep_arrival_order() {
        let mut parser = FrameParser::new();
        let mut bytes = test_sse::job_state(1, 1, None, "pending", "Job criado.");
        bytes.extend(test_sse::keep_alive());
        bytes.extend(test_sse::progress(1, 1, 1, "a"));
        bytes.extend(test_sse::progress(1, 1, 1, "b"));
        // Quadro final incompleto fica retido.
        bytes.extend(b"event: progress\ndata: {\"job_id\":1,");
        let events = feed_all(&mut parser, &bytes);
        let kinds: Vec<&str> = events
            .iter()
            .map(|e| match e {
                LiveEvent::JobState(_) => "state",
                LiveEvent::Progress(p) if p.message == "a" => "a",
                LiveEvent::Progress(_) => "b",
                LiveEvent::Warning(_) => "warning",
            })
            .collect();
        assert_eq!(kinds, ["state", "a", "b"]);
        let rest = feed_all(&mut parser, b"\"document_id\":1,\"message\":\"c\"}\n\n");
        assert_eq!(rest.len(), 1);
    }

    #[test]
    fn crlf_line_endings_and_multiple_data_lines_are_accepted() {
        let mut parser = FrameParser::new();
        let events = feed_all(
            &mut parser,
            b"event: progress\r\ndata: {\"job_id\":1,\r\ndata: \"document_id\":2}\r\n\r\n",
        );
        assert_eq!(events.len(), 1);
        assert!(matches!(&events[0], LiveEvent::Progress(p) if p.document_id == 2));
    }

    #[test]
    fn frame_over_the_cap_ends_the_stream() {
        let mut parser = FrameParser::new();
        let big = test_sse::oversized(MAX_FRAME_BYTES);
        assert_eq!(parser.feed(&big), Err(FrameTooLarge));
    }

    #[test]
    fn cap_counts_bytes_across_chunks_and_resets_between_frames() {
        let mut parser = FrameParser::new();
        // Vários quadros pequenos somam bem mais que o teto sem estourar: o contador zera a cada quadro.
        let small = test_sse::progress(1, 1, 1, &"y".repeat(1000));
        for _ in 0..(2 * MAX_FRAME_BYTES / small.len()) {
            assert_eq!(parser.feed(&small).unwrap().len(), 1);
        }
        // Um quadro único entregue em pedaços ainda estoura.
        let big = test_sse::oversized(MAX_FRAME_BYTES);
        let mut result = Ok(Vec::new());
        for piece in big.chunks(64 * 1024) {
            result = parser.feed(piece);
            if result.is_err() {
                break;
            }
        }
        assert_eq!(result, Err(FrameTooLarge));
    }

    #[test]
    fn frame_exactly_at_the_cap_is_accepted() {
        let mut parser = FrameParser::new();
        let head = b"event: progress\ndata: {\"job_id\":1,\"document_id\":1,\"message\":\"";
        let tail = b"\"}\n\n";
        let filler = MAX_FRAME_BYTES - head.len() - tail.len();
        let mut bytes = head.to_vec();
        bytes.extend(std::iter::repeat_n(b'z', filler));
        bytes.extend(tail);
        assert_eq!(bytes.len(), MAX_FRAME_BYTES);
        assert_eq!(parser.feed(&bytes).unwrap().len(), 1);
    }

    #[test]
    fn batch_carries_project_and_generation_and_skips_empty() {
        assert!(into_batch(1, 1, Vec::new()).is_none());
        let mut parser = FrameParser::new();
        let mut bytes = test_sse::job_state(2, 3, Some(1), "running", "Job iniciado.");
        bytes.extend(test_sse::warning(2, 3, 1, "Aviso."));
        let batch = into_batch(42, 7, feed_all(&mut parser, &bytes)).unwrap();
        assert_eq!((batch.project_id, batch.generation), (42, 7));
        let kinds: Vec<LiveKind> = batch.events.iter().map(|i| i.kind).collect();
        assert_eq!(kinds, [LiveKind::JobState, LiveKind::Warning]);
        assert_eq!(batch.events[0].status.as_deref(), Some("running"));
    }
}
