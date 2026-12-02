import { afterEach } from "vitest";
import { cleanup } from "@testing-library/react";

afterEach(() => cleanup());

// jsdom 에는 object URL 이 없어서 테스트용으로 채웁니다.
if (!("createObjectURL" in URL)) {
  Object.assign(URL, { createObjectURL: () => "blob:test", revokeObjectURL: () => undefined });
}
