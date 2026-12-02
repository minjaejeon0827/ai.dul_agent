import { describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { App } from "./App";
import { ApiClient } from "./api";
import { validateDrawing } from "./pages/DrawingPage";

function signedInApi(overrides: Partial<ApiClient> = {}): ApiClient {
  const api = new ApiClient("", vi.fn() as unknown as typeof fetch);
  api.setToken("t");
  return Object.assign(api, overrides);
}

describe("App", () => {
  it("shows the login form first", () => {
    render(<App api={new ApiClient("", vi.fn() as unknown as typeof fetch)} />);
    expect(screen.getByRole("button", { name: "로그인" })).toBeTruthy();
  });

  it("renders the recommended quote with source, translation label and reason", async () => {
    const recommend = vi.fn().mockResolvedValue({
      request_id: "r", recommendation_id: "rec_0123456789abcdef", status: "ok",
      quote: { quote_id: "Q060", text: "천 리 길도 한 걸음부터", author: "속담", work_title: "한국 속담", source_type: "속담",
               source: "국립국어원 표준국어대사전", source_url: null, translator: null, translation_type: "none", original_text: null },
      reason: "작게 시작해도 괜찮다는 마음을 전해요.", matched_topics: ["STUDY"], matched_messages: ["SMALL_START"],
      safety_notice: null, block_code: null, engine: { llm: "offline-rules" }, reused: false, latency_ms: 7,
    });
    render(<App api={signedInApi({ recommend })} />);
    fireEvent.change(screen.getByLabelText("어떤 이야기를 나눴나요?"), { target: { value: "수행평가를 미루고 있다고 함." } });
    fireEvent.click(screen.getByRole("button", { name: "문장 추천받기" }));
    await waitFor(() => expect(screen.getByText("천 리 길도 한 걸음부터")).toBeTruthy());
    expect(screen.getByText("작게 시작해도 괜찮다는 마음을 전해요.")).toBeTruthy();
    expect(screen.getByText("작은 시작")).toBeTruthy();

    // 다른 문장 보기: 방금 본 ID 를 recent_quote_ids 로 보냄
    fireEvent.click(screen.getByRole("button", { name: "다른 문장 보기" }));
    await waitFor(() => expect(recommend).toHaveBeenCalledTimes(2));
    expect(recommend.mock.calls[1]![0].recent_quote_ids).toEqual(["Q060"]);
  });

  it("shows help resources instead of a quote when a crisis signal is returned", async () => {
    const recommend = vi.fn().mockResolvedValue({
      request_id: "r", recommendation_id: null, status: "no_result", quote: null, reason: null, matched_topics: [],
      matched_messages: [], block_code: "CRISIS:SELF_HARM", engine: { llm: "offline-rules" }, reused: false, latency_ms: 3,
      safety_notice: { message: "지금 많이 힘들구나.", resources: [{ name: "자살예방상담전화", contact: "109 (24시간)", note: "" }] },
    });
    render(<App api={signedInApi({ recommend })} />);
    fireEvent.change(screen.getByLabelText("어떤 이야기를 나눴나요?"), { target: { value: "죽고 싶다고 함." } });
    fireEvent.click(screen.getByRole("button", { name: "문장 추천받기" }));
    await waitFor(() => expect(screen.getByText("109 (24시간)")).toBeTruthy());
    expect(screen.queryByRole("button", { name: "다른 문장 보기" })).toBeNull();
  });
});

describe("validateDrawing", () => {
  it("accepts PNG/JPG up to 5MB and rejects the rest", () => {
    expect(validateDrawing({ type: "image/png", size: 1000 })).toBeNull();
    expect(validateDrawing({ type: "image/gif", size: 1000 })).toContain("PNG");
    expect(validateDrawing({ type: "image/jpeg", size: 6 * 1024 * 1024 })).toContain("5MB");
    expect(validateDrawing({ type: "image/png", size: 0 })).toContain("빈 파일");
  });
});
