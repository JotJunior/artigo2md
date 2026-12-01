// Navegação por teclado entre abas (padrão ARIA de abas): setas, Home e End.

/** Aba que a tecla pede a partir da atual, ou `null` quando a tecla não navega entre abas. */
export function tabKeyTarget<T extends string>(ids: readonly T[], current: T, key: string): T | null {
  const index = ids.indexOf(current);
  const last = ids.length - 1;
  if (index < 0 || last < 0) return null;
  switch (key) {
    case "ArrowRight":
      return ids[index >= last ? 0 : index + 1]!;
    case "ArrowLeft":
      return ids[index <= 0 ? last : index - 1]!;
    case "Home":
      return ids[0]!;
    case "End":
      return ids[last]!;
    default:
      return null;
  }
}
