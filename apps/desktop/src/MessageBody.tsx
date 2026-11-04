/** Small safe block renderer: text, headings, lists and fenced code. Never HTML. */
export default function MessageBody({ content }: { content: string }) {
  const lines = content.split('\n');
  const blocks = [];
  for (let i = 0; i < lines.length;) {
    if (/^```/.test(lines[i])) {
      const language = lines[i++].slice(3).trim().slice(0, 40), code = [];
      while (i < lines.length && !/^```\s*$/.test(lines[i])) code.push(lines[i++]);
      if (i < lines.length) i++;
      blocks.push(<div className="message-code" key={blocks.length}><span>{language || 'Code'}</span><pre tabIndex={0}><code>{code.join('\n')}</code></pre></div>);
    } else if (/^#{1,3} /.test(lines[i])) {
      blocks.push(<h3 key={blocks.length}>{lines[i++].replace(/^#{1,3} /, '')}</h3>);
    } else if (/^\s*[-*] /.test(lines[i])) {
      const items = [];
      while (i < lines.length && /^\s*[-*] /.test(lines[i])) items.push(<li key={i}>{lines[i++].replace(/^\s*[-*] /, '')}</li>);
      blocks.push(<ul key={blocks.length}>{items}</ul>);
    } else if (!lines[i].trim()) i++;
    else {
      const paragraph = [lines[i++]];
      while (i < lines.length && lines[i].trim() && !/^(```|#{1,3} |\s*[-*] )/.test(lines[i])) paragraph.push(lines[i++]);
      blocks.push(<p key={blocks.length}>{paragraph.join('\n')}</p>);
    }
  }
  return <div className="message-body">{blocks}</div>;
}
