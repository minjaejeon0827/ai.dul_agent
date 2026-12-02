import type { SafetyNotice } from "../api";

/** 위기 신호가 감지되면 문장 대신 도움 기관을 먼저 보여 줍니다. */
export function SafetyPanel({ notice }: { notice: SafetyNotice }) {
  return (
    <section className="safety" role="alert" aria-labelledby="safety-title">
      <h2 id="safety-title">지금은 문장보다 사람의 도움이 먼저예요</h2>
      <p>{notice.message}</p>
      <ul>
        {notice.resources.map((r) => (
          <li key={r.name}>
            <strong>{r.name}</strong>
            <span className="safety__contact">{r.contact}</span>
            <span className="safety__note">{r.note}</span>
          </li>
        ))}
      </ul>
    </section>
  );
}
