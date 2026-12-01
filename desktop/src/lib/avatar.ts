// Marca visual de um projeto: iniciais do nome e uma de seis cores fixas, escolhida pelo próprio nome.
// É só decoração: o nome completo aparece sempre ao lado.

export const AVATAR_HUES = 6;

export function projectInitials(name: string): string {
  const words = name.trim().split(/\s+/).filter(Boolean);
  if (words.length === 0) return "?";
  const first = (word: string): string => Array.from(word)[0] ?? "";
  const letters = words.length === 1 ? Array.from(words[0]!).slice(0, 2).join("") : first(words[0]!) + first(words[1]!);
  return letters.toLocaleUpperCase("pt-BR");
}

export function projectHue(name: string): number {
  let hash = 0;
  for (const char of name) hash = (hash * 31 + (char.codePointAt(0) ?? 0)) >>> 0;
  return hash % AVATAR_HUES;
}
