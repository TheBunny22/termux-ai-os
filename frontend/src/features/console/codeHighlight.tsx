import type { ReactNode } from "react";

type TokenKind = "comment" | "string" | "keyword" | "number" | "property" | "plain";

interface LangRules {
  comment: RegExp;
  keywords: Set<string>;
}

const PYTHON_KW = new Set([
  "def", "class", "return", "import", "from", "as", "if", "elif", "else", "for", "while",
  "break", "continue", "try", "except", "finally", "with", "async", "await", "yield",
  "pass", "raise", "lambda", "and", "or", "not", "in", "is", "None", "True", "False", "self",
]);

const JS_KW = new Set([
  "function", "const", "let", "var", "return", "import", "export", "from", "default",
  "if", "else", "for", "while", "switch", "case", "break", "continue", "try", "catch",
  "finally", "throw", "new", "class", "extends", "async", "await", "typeof", "instanceof",
  "interface", "type", "enum", "true", "false", "null", "undefined", "this", "void",
]);

const SHELL_KW = new Set([
  "if", "then", "else", "elif", "fi", "for", "do", "done", "while", "case", "esac",
  "export", "local", "set", "unset", "cd", "echo", "exit", "return", "source", "true", "false",
]);

const SQL_KW = new Set([
  "SELECT", "FROM", "WHERE", "INSERT", "INTO", "VALUES", "UPDATE", "SET", "DELETE",
  "CREATE", "TABLE", "ALTER", "DROP", "INDEX", "ON", "JOIN", "LEFT", "INNER", "AND",
  "OR", "NOT", "NULL", "AS", "ORDER", "BY", "GROUP", "LIMIT", "DESC", "ASC", "PRAGMA",
  "BEGIN", "COMMIT", "ROLLBACK", "EXISTS", "PRIMARY", "KEY", "REFERENCES", "CASCADE",
]);

const RULES_BY_LANG: Record<string, LangRules> = {
  py: { comment: /^#.*$/m, keywords: PYTHON_KW },
  python: { comment: /^#.*$/m, keywords: PYTHON_KW },
  js: { comment: /^\/\/.*$/m, keywords: JS_KW },
  jsx: { comment: /^\/\/.*$/m, keywords: JS_KW },
  ts: { comment: /^\/\/.*$/m, keywords: JS_KW },
  tsx: { comment: /^\/\/.*$/m, keywords: JS_KW },
  javascript: { comment: /^\/\/.*$/m, keywords: JS_KW },
  typescript: { comment: /^\/\/.*$/m, keywords: JS_KW },
  sh: { comment: /^#.*$/m, keywords: SHELL_KW },
  bash: { comment: /^#.*$/m, keywords: SHELL_KW },
  shell: { comment: /^#.*$/m, keywords: SHELL_KW },
  zsh: { comment: /^#.*$/m, keywords: SHELL_KW },
  sql: { comment: /^--.*$/m, keywords: SQL_KW },
  yaml: { comment: /^#.*$/m, keywords: new Set(["true", "false", "null"]) },
  yml: { comment: /^#.*$/m, keywords: new Set(["true", "false", "null"]) },
  toml: { comment: /^#.*$/m, keywords: new Set(["true", "false"]) },
  json: { comment: /^$/, keywords: new Set(["true", "false", "null"]) },
};

const MASTER_TOKEN_RE =
  /(#[^\n]*|\/\/[^\n]*|--[^\n]*|\/\*[\s\S]*?\*\/|"""[\s\S]*?"""|'''[\s\S]*?'''|"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|`(?:\\.|[^`\\])*`|\b\d+(?:\.\d+)?\b|\b[A-Za-z_][A-Za-z0-9_]*\b)/g;

export function highlightCode(code: string, language: string): ReactNode[] {
  const norm = language.trim().toLowerCase();
  const rules = RULES_BY_LANG[norm];
  if (!rules) {
    return [code];
  }

  const nodes: ReactNode[] = [];
  let lastIndex = 0;
  let seq = 0;
  const isSql = norm === "sql";
  const isJson = norm === "json";
  MASTER_TOKEN_RE.lastIndex = 0;
  let match: RegExpExecArray | null;

  while ((match = MASTER_TOKEN_RE.exec(code)) !== null) {
    if (match.index > lastIndex) {
      nodes.push(code.slice(lastIndex, match.index));
    }
    const tok = match[0];
    let kind: TokenKind = "plain";

    if (
      (tok.startsWith("#") && !isSql && !isJson) ||
      (tok.startsWith("//") && (norm.startsWith("j") || norm.startsWith("t"))) ||
      (tok.startsWith("--") && isSql) ||
      tok.startsWith("/*")
    ) {
      kind = "comment";
    } else if (
      tok.startsWith('"') ||
      tok.startsWith("'") ||
      tok.startsWith("`")
    ) {
      if (isJson && code.slice(match.index + tok.length).match(/^\s*:/)) {
        kind = "property";
      } else {
        kind = "string";
      }
    } else if (/^\d/.test(tok)) {
      kind = "number";
    } else if (
      rules.keywords.has(tok) ||
      (isSql && rules.keywords.has(tok.toUpperCase()))
    ) {
      kind = "keyword";
    }

    if (kind === "plain") {
      nodes.push(tok);
    } else {
      nodes.push(
        <span key={`t-${seq++}`} className={`tok-${kind}`}>
          {tok}
        </span>,
      );
    }
    lastIndex = match.index + tok.length;
  }

  if (lastIndex < code.length) {
    nodes.push(code.slice(lastIndex));
  }
  return nodes;
}
