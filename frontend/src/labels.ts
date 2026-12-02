import type { TopicCode } from "./api";

export const TOPICS: { code: TopicCode; label: string }[] = [
  { code: "STUDY", label: "학업" },
  { code: "CAREER", label: "진로" },
  { code: "FRIEND", label: "친구" },
  { code: "FAMILY", label: "가족" },
  { code: "SELF", label: "외모·자신감" },
  { code: "EMOTION", label: "감정" },
];

export const TOPIC_LABEL: Record<string, string> = Object.fromEntries(TOPICS.map((t) => [t.code, t.label]));

export const MESSAGE_LABEL: Record<string, string> = {
  COMFORT: "위로",
  EFFORT: "노력 인정",
  SELF_ACCEPT: "자기 수용",
  REST: "쉼",
  SMALL_START: "작은 시작",
  HELP: "도움 요청",
  RELATION: "관계",
  BE_YOURSELF: "나다움",
  GROWTH: "성장",
  HOPE: "희망",
};

// 예시 상황: 골든셋의 '개발용(dev)' 케이스에서 골랐습니다(홀드아웃 문장은 화면에 쓰지 않음).
export const EXAMPLES: { title: string; summary: string; topics?: TopicCode[] }[] = [
  { title: "노력했지만 실망", summary: "기말고사를 정말 열심히 준비했는데 성적이 기대만큼 안 나와서 실망했다고 함." },
  { title: "시작이 망설여짐", summary: "수행평가가 세 개나 겹쳐서 어디서부터 해야 할지 몰라 며칠째 미루고 있다고 함. 작게라도 시작할 방법을 원함." },
  { title: "조언보다 위로", summary: "요즘 공부가 너무 힘든데 조언은 듣고 싶지 않고 그냥 위로받고 싶다고 함." },
  { title: "진로와 가족", summary: "하고 싶은 게 없어서 진로가 막막한데 부모님은 자꾸 정해 주려고 해서 답답하다고 함.", topics: ["CAREER", "FAMILY"] },
  { title: "범위 밖 질문", summary: "내일 서울 날씨 알려 줘." },
];

export const TRANSLATION_LABEL: Record<string, string> = {
  original: "원문",
  self: "자체 번역",
  self_translation: "자체 번역",
  published: "공개 번역",
  none: "원문",
};
