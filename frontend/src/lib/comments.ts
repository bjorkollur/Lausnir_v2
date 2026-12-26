/** The generated markdown carries HTML comments: `<!-- bls. 11 -->` where a printed page begins and
 *  markers such as `<!-- VERDICT -->`. react-markdown prints comments as text, so page marks are
 *  turned into "[bls. 11]", which the reader needs for exact references, and the rest is removed.
 */
export function showPageMarks(markdown: string): string {
  return markdown
    .replace(/<!-- (bls\. \d+) -->(?=\S)/g, "[$1] ")
    .replace(/<!-- (bls\. \d+) -->/g, "[$1]")
    .replace(/<!--(?:(?!-->)[\s\S])*-->/g, "");
}
