import { answerBlocks, answerParts } from "../domain/answerText";

function inlineAnswer(text: string) {
  return answerParts(text).map(({ tag: Tag, text }, index) =>
    Tag ? <Tag key={index}>{text}</Tag> : text);
}

export function AgentAnswer({ content, coaching = false }: { content: string; coaching?: boolean }) {
  return <div className={`agent-answer ${coaching ? "dock-coaching-body" : "dock-message"}`}>
    <span className="sr-only">Orbit Agent: </span>
    {answerBlocks(content).map(({ tag: Tag, lines, start }, index) => {
      if (Tag === "p" || Tag === "strong") return <Tag key={index}>{inlineAnswer(lines.join("\n"))}</Tag>;
      const items = lines.map((line, i) => <li key={i}>{inlineAnswer(line)}</li>);
      return Tag === "ol" ? <ol key={index} start={start}>{items}</ol> : <ul key={index}>{items}</ul>;
    })}
  </div>;
}
