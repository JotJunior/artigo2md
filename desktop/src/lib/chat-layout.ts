// Layout da aba Assistente (decisão 1.1.5, research "Layout (CHK024)"): metas de projeto, não dado externo.
// A lista de conversas recolhe a uma faixa de ícones; o painel de PDF tem divisor arrastável.

/** Largura mínima do painel de PDF ao lado da conversa (px). */
export const PDF_PANEL_MIN_WIDTH = 300;
/** Largura mínima da conversa ao lado do painel de PDF (px). */
export const CONVERSATION_MIN_WIDTH = 320;
/** Passo do teclado no divisor (px), o mesmo da barra lateral. */
export const PDF_PANEL_KEY_STEP = 16;

/** Estado da lista: `auto` segue a cedência por largura; `collapsed`/`expanded` são escolha da pessoa. */
export type AssistantListState = "auto" | "collapsed" | "expanded";

/** Maior largura do painel que ainda deixa o mínimo da conversa em `available` px (nunca abaixo do mínimo do painel). */
export function pdfPanelMaxWidth(available: number): number {
  return Math.max(PDF_PANEL_MIN_WIDTH, Math.floor(available - CONVERSATION_MIN_WIDTH));
}

/** Prende a largura pedida entre o mínimo do painel e o máximo que `available` comporta. */
export function clampPdfPanelWidth(value: number, available: number): number {
  return Math.min(pdfPanelMaxWidth(available), Math.max(PDF_PANEL_MIN_WIDTH, Math.round(value)));
}

/**
 * Teclado no divisor. O painel fica à direita: seta para a esquerda o alarga, seta para a direita o estreita;
 * Home vai ao mínimo e End ao máximo. Outras teclas: `null`.
 */
export function pdfPanelKeyWidth(key: string, width: number, max: number, step = PDF_PANEL_KEY_STEP): number | null {
  const top = Math.max(PDF_PANEL_MIN_WIDTH, max);
  const clamp = (value: number): number => Math.min(top, Math.max(PDF_PANEL_MIN_WIDTH, Math.round(value)));
  switch (key) {
    case "ArrowLeft":
      return clamp(width + step);
    case "ArrowRight":
      return clamp(width - step);
    case "Home":
      return PDF_PANEL_MIN_WIDTH;
    case "End":
      return top;
    default:
      return null;
  }
}
