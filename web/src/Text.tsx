import { Fragment } from "react";

/** Passage text as stored: prose, or a table serialised as Markdown pipes by the chunker. */
export function isTable(text: string): boolean {
  return /^\s*\|.*\|\s*$/m.test(text) && /\|\s*-{3,}/.test(text);
}

/** Renders Markdown-pipe table lines as a table and everything else as text, with `marks`
 *  (character ranges into `text`) highlighted. */
export function RichText({ text, marks = [] }: { text: string; marks?: [number, number][] }) {
  const blocks: { start: number; end: number; table: boolean }[] = [];
  let pos = 0;
  for (const line of text.split("\n")) {
    const end = pos + line.length;
    const table = /^\s*\|.*\|\s*$/.test(line);
    const last = blocks[blocks.length - 1];
    if (last && last.table === table) last.end = end;
    else blocks.push({ start: pos, end, table });
    pos = end + 1;
  }
  return (
    <>
      {blocks.map((b, i) =>
        b.table ? (
          <Table key={i} text={text} start={b.start} end={b.end} marks={marks} />
        ) : (
          <Fragment key={i}>
            <Marked text={text} start={b.start} end={b.end} marks={marks} />
            {b.end < text.length ? "\n" : ""}
          </Fragment>
        ),
      )}
    </>
  );
}

function Table({ text, start, end, marks }: { text: string; start: number; end: number; marks: [number, number][] }) {
  const rows: [number, number][][] = [];
  let pos = start;
  for (const line of text.slice(start, end).split("\n")) {
    const lineStart = pos;
    pos += line.length + 1;
    if (/^\s*\|(\s*:?-{3,}:?\s*\|)+\s*$/.test(line)) continue;
    const cells: [number, number][] = [];
    let i = line.indexOf("|");
    while (i >= 0) {
      const j = line.indexOf("|", i + 1);
      if (j < 0) break;
      cells.push([lineStart + i + 1, lineStart + j]);
      i = j;
    }
    if (cells.length && cells.some(([a, b]) => text.slice(a, b).trim())) rows.push(cells);
  }
  return (
    <div className="mdtable">
      <table>
        <tbody>
          {rows.map((cells, r) => (
            <tr key={r}>
              {cells.map(([a, b], c) => {
                const v = text.slice(a, b).trim();
                const numeric = /^[($\-—–]*[\d.,]+%?\)?$/.test(v) || v === "—" || v === "-";
                return (
                  <td key={c} className={numeric ? "is-num" : ""}>
                    <Marked text={text} start={a} end={b} marks={marks} trim />
                  </td>
                );
              })}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function Marked(props: { text: string; start: number; end: number; marks: [number, number][]; trim?: boolean }) {
  const { text, start, end, marks, trim } = props;
  const out: { s: string; m: boolean }[] = [];
  let pos = start;
  for (const [a, b] of marks) {
    const s = Math.max(a, pos);
    const e = Math.min(b, end);
    if (e <= s) continue;
    if (s > pos) out.push({ s: text.slice(pos, s), m: false });
    out.push({ s: text.slice(s, e), m: true });
    pos = e;
  }
  if (pos < end) out.push({ s: text.slice(pos, end), m: false });
  if (trim && out.length) {
    out[0].s = out[0].s.replace(/^\s+/, "");
    out[out.length - 1].s = out[out.length - 1].s.replace(/\s+$/, "");
  }
  return <>{out.map((p, i) => (p.m ? <mark key={i}>{p.s}</mark> : <Fragment key={i}>{p.s}</Fragment>))}</>;
}

/** Character ranges of each quote found in `text`, sorted. */
export function findRanges(text: string, quotes: string[]): [number, number][] {
  const out: [number, number][] = [];
  for (const q of quotes) {
    const needle = q.trim();
    const i = needle ? text.indexOf(needle) : -1;
    if (i >= 0) out.push([i, i + needle.length]);
  }
  return out.sort((a, b) => a[0] - b[0]);
}
