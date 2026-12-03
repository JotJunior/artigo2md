// Tipos mínimos de `node:fs` só para o teste de paridade da regex de marcadores (evita depender de @types/node).
declare module "node:fs" {
  export function readFileSync(path: string, encoding: "utf8"): string;
}
