# [초안] 아동가족학·심리·발달 AI 에이전트용 상업 이용 가능 Open API 정리

Nov 28, 2026 · @전민재

## PDF 분석 요약과 판정 기준

모델은 상업 이용에 문제가 없습니다. Qwen3.8-27B와 Qwen3-Embedding이 모두 Apache 2.0이어서, 실제로 확인할 것은 데이터 라이선스뿐입니다.

**인턴 프로젝트 제안서(261124) 핵심**

- 4주 동안 웹 MVP를 만듭니다. 핵심 기능은 화면과 분리된 API로 구현합니다.
- **① 오늘의 문장:** 청소년의 고민·대화 요약을 받아 등록된 인용문의 ID·원문·저자·작품명·출처·선정 이유를 반환합니다.
  - 고민 주제 6개: 학업·성적·집중, 진로·적성·미래, 친구·또래 관계, 가족·부모와의 관계, 외모·자기비교·자신감, 감정·스트레스·휴식
  - 문구마다 주제 태그, 메시지 태그, 의미·적합한 상황, 주의할 맥락을 붙입니다.
  - 후보 300\~500개를 모아 100\~150개를 선별하고, 주제별로 15개 이상을 확보합니다.
  - 인용문은 임의로 고쳐 쓰지 않고, AI가 만든 문장을 인용문처럼 표시하지 않습니다.
  - 가상 고민 18개 이상으로 적합성·반복·출처 정확성을 점검합니다.
- **② 무슨 그림일까?:** 아이가 그림을 올리면 AI가 최대 3회 추측합니다. 정답은 아이가 정합니다.
  - 그림 실력 평가나 심리·발달 해석은 하지 않습니다.
  - 업로드한 이미지는 기본적으로 영구 저장하지 않습니다.
- 인턴 범위에서 모델 학습은 빠져 있습니다. 출처를 표시했다고 이용이 허락되는 것은 아닙니다(저작권법 제28조와 제37조는 별개입니다).

**API 판정 기준**

1. 상업적으로 써도 되는가
2. 가공하거나 AI 학습에 써도 되는가
3. 데이터를 다시 배포하는 것이 금지돼 있는가

판정은 세 가지로 표시합니다. **가능**은 상업 이용과 학습이 허용된 경우, **조건부**는 일부 제외나 확인이 필요한 경우, **불가**는 상업 이용이 금지된 경우입니다.

**모델 라이선스**

- [Qwen3.8-27B](https://rits.shanghai.nyu.edu/ai/qwen3-8-27b-one-gpu/)는 2026년 8월 14일 공개된 27B dense 비전-언어 모델이고 Apache 2.0입니다. 이미지와 영상도 처리하므로 ② 그림 놀이도 같은 모델로 할 수 있습니다.
- [Qwen3-Embedding](https://qwenlm.github.io/blog/qwen3-embedding) 0.6B·4B·8B도 Apache 2.0입니다.

**국내 제도 변화: 공공누리 제0유형과 AI유형(2026년 1월 28일 신설)**

- [AI유형](https://eiec.kdi.re.kr/policy/materialView.do?num=277285)이 붙은 공공저작물은 원래 상업 이용이나 변경이 금지돼 있어도 AI 학습 용도로는 쓸 수 있습니다.
- 학습한 모델은 상업적으로 써도 되지만, 그 저작물로 만든 학습 데이터를 다시 파는 것은 [금지](https://www.mods.go.kr/menu.es?mid=a10706000000)됩니다.
- 원래 저작물과 같거나 실질적으로 비슷한 결과물이 나오지 않도록 [기술적 조치](https://nl.go.kr/NL/contents/N70600000000.do)를 해야 합니다.

## 국내: 아동·청소년·가족 통계와 조사 데이터

발달·상담 분야의 핵심 데이터는 육아정책연구소 패널 API와 성평등가족부 청소년 상담 API입니다. 둘 다 이용허락범위 제한이 없습니다. 한국청소년정책연구원 패널은 공공누리 제4유형이라 상업적 학습에 쓸 수 없습니다.

| 상태 | API | 판정 | 이용 조건 | 쓸 곳 |
| --- | --- | --- | --- | --- |
| 신청 | [KOSIS 공유서비스 OpenAPI (국가데이터처)](https://kosis.kr/serviceInfo/applicationClause.do) | 가능 | 약관 제8조에 따라 상업적 활용 가능. 국제통계 등 라이선스 제약 자료는 제외될 수 있음 | 사회조사, 아동·청소년 통계 실시간 조회 MCP 도구. SDMX·JSON·XLS·XML, REST |
| 신청 | [육아정책연구소 한국아동패널 설문 응답 API](https://www.data.go.kr/data/15156156/openapi.do) | 가능 | 이용허락범위 제한 없음 | 출생부터 추적한 아동 성장·발달 설문 문항과 응답. 발달 분야 핵심 자료 |
| 신청 | [육아정책연구소 영유아교육·보육패널 주요 통계 API](https://www.data.go.kr/data/15156169/openapi.do) | 가능 | 이용허락범위 제한 없음 | 아동 신장·체중, 가구소득, K-DST 등 발달 지표 |
| 신청 | [성평등가족부 청소년 상담 상태별 정신건강 문제 현황 API](https://www.data.go.kr/data/15125196/openapi.do) | 가능 | 이용허락범위 제한 없음 | PDF의 ‘감정·스트레스·휴식’ 주제와 연결 |
| 신청 | [성평등가족부 청소년 상담 학업·진로 문제 현황 API](https://www.data.go.kr/data/15125192/openapi.do) | 가능 | 이용허락범위 제한 없음 | PDF의 ‘학업’·‘진로’ 주제와 연결 |
| 신청 | [성평등가족부 청소년상담복지센터 시설 정보 API](https://www.data.go.kr/data/15109781/openapi.do) | 가능 | 무료, 개발·운영 자동승인 | 심리검사 가능 여부, 상담 인력 수 등. 위기 상황에서 상담기관 연결 도구 |
| 신청 | [한국청소년상담복지개발원 청소년1388 이용자 문제상태 현황](https://www.data.go.kr/data/15153570/fileData.do) | 가능 | 이용허락범위 제한 없음. 파일 데이터지만 포털이 API로 자동 변환 | 게시판·댓글 상담 이용자의 문제 유형과 웹심리검사 결과 |
| 제외 | [지표누리 OpenAPI](https://index.go.kr/unity/openApi/openApiIntro.do) | 조건부 | 약관이 서로 충돌. ‘원칙적 비상업, 상업 이용은 별도 계약’과 ‘영리적 이용도 금지하지 않음’이 함께 적혀 있음 | 사용 전 기관 문의 필요 |
| 제외 | [한국청소년정책연구원 한국아동청소년패널](https://www.data.go.kr/data/15152801/fileData.do) | 불가 | 공공누리 제4유형(출처표시, 상업적 이용금지, 변경금지). 같은 기관의 다른 패널 API도 제4유형으로 표시됨 | AI유형이 추가되는지 지켜볼 것 |

## 국내: 진로·법령·인용문 (에이전트 도구용)

① 오늘의 문장에는 한국저작권위원회 공유(만료)저작물 API가 가장 중요합니다. PDF의 인용문 예시들은 이용 허락을 받은 목록이 아니어서, 만료 저작물 위주로 후보를 모으는 것이 가장 안전합니다.

| 상태 | API | 판정 | 이용 조건 | 쓸 곳 |
| --- | --- | --- | --- | --- |
| 신청 | [한국저작권위원회 공유(만료)저작물 API](https://www.data.go.kr/data/15158766/openapi.do) | 가능 | 공공누리 제1유형 + ‘제3자 권리 포함’ 표시. [저작자 사후 70년이 지난 만료 저작물](https://www.data.go.kr/data/1454/linked.do)은 별도 허락 없이 자유 이용 | 저작물 약 16만 건의 제목·저작자·제작연도 조회. 인용문 후보 수집 |
| 신청 | [커리어넷 OpenAPI (한국직업능력연구원)](https://www.data.go.kr/data/15057133/openapi.do) | 가능 | 공공누리 제1유형. ‘제3자 권리 포함’ 표시가 있어 콘텐츠별 저작권 확인 필요. [회원가입·인증키 신청·담당자 승인](https://www.career.go.kr/cnet/front/openapi/openApiUseGuideCenter.do) 필요 | 직업정보, 주니어 직업정보, 학과정보, 진로상담, 진로심리검사. PDF의 ‘진로·적성·미래’ 주제 |
| 신청 | [법제처 국가법령정보·생활법령 API](https://easylaw.go.kr/CSP/InfoCopyright.laf) | 가능 | 법률·고시·판결은 [저작권법 제7조](https://korea.legal/wiki/%ec%a0%80%ec%9e%91%ea%b6%8c%eb%b2%95-%ec%a0%9c7%ec%a1%b0/)에 따라 보호 대상이 아님. 생활법령정보는 영리 목적 포함 자유 활용 | 아동복지법, 가정폭력, 양육 관련 질문에 답하는 도구 |

## 국내: AI 학습용 데이터 (PEFT 학습 원천)

AI Hub 데이터로 학습한 모델은 상업적으로 팔 수 있습니다. 단, AI Hub 데이터를 썼다는 사실을 명시해야 하고, 데이터를 가공해 다시 배포하는 것은 원칙적으로 안 됩니다.

| 상태 | API·데이터 | 판정 | 이용 조건 | 쓸 곳 |
| --- | --- | --- | --- | --- |
| 보류 | [AI Hub (aihubshell + API 키)](https://www.aihub.or.kr/static/pdf/aihubshell_%EA%B0%80%EC%9D%B4%EB%93%9C.pdf) | 가능 | [학습한 모델·서비스는 영리 판매 가능, 출처 명시 필수, 재가공 배포 불가](https://www.data.go.kr/data/15146382/fileData.do). 로그인 후 API 키 발급, 데이터셋별 다운로드 승인 | [AI 기반 아동 미술심리 진단 그림 데이터](https://www.aihub.or.kr/aihubdata/data/view.do?currMenu=115&topMenu=100&searchKeyword=AI%20%EA%B8%B0%EB%B0%98%20%EC%95%84%EB%8F%99%20%EB%AF%B8%EC%88%A0%EC%8B%AC%EB%A6%AC%20%EC%A7%84%EB%8B%A8%20%EA%B7%B8%EB%A6%BC%20%EB%8D%B0%EC%9D%B4%ED%84%B0&aihubDataSe=data&dataSetSn=71399) [웰니스 대화 스크립트, 감성 대화 말뭉치](https://www.koreascience.kr/article/CFKO202306643316130.pdf)로 공감형 대화 말투 LoRA 학습. 한국어 아동 음성 데이터 |
| 제외 | [AI Hub 독자 AI 파운데이션 모델 데이터 29종](https://eiec.kdi.re.kr/policy/materialView.do?num=285918) | 조건부 | 2026년 8월 27일 공개. 대한민국 국민이면 무료, 일부는 별도 신청. [일부는 안심존에서만 이용 가능](https://www.shinkim.com/kor/media/newsletter/3476)해 상업 이용 범위 사전 점검 필요 | 대규모 사후학습·레드티밍 데이터 |
| 제외 | 국립국어원 모두의 말뭉치 | 조건부 | 전자책을 출판할 권리가 있어도 AI 학습 데이터로 복제할 권리까지 있는 것은 아니라는 [판결](https://bizhankook.com/articles/woongjin-loses-ai-copyright-lawsuit.html)이 있었음 | 상업적 학습에는 피하는 편을 권장 |

## 해외: 학술 문헌 (임베딩 RAG와 도메인 QA 생성)

문헌은 OpenAlex와 PMC 상업 이용 허용 묶음을 주로 쓰면 됩니다. Semantic Scholar는 기본 라이선스상 상업적 ML 학습이 막혀 있습니다.

| 상태 | API | 판정 | 이용 조건 | 쓸 곳 |
| --- | --- | --- | --- | --- |
| 제외 | [OpenAlex](https://help.openalex.org/hc/en-us/articles/24397762024087-Pricing) | 가능 | 데이터는 CC0이라 자유롭게 사용·배포. 논문 원문 라이선스는 사본마다 다르므로 [라이선스 필터](https://help.openalex.org/data/licenses/)(cc-by, public-domain)로 걸러 사용. [무료 API 키](https://developers.openalex.org) 필요 | 아동·가족·발달심리 문헌 검색 도구, RAG 코퍼스 |
| 제외 | [Crossref REST API](https://www.crossref.org/documentation/retrieve-metadata/) | 가능 | 초록을 제외한 거의 모든 메타데이터는 제한 없이 재사용. 초록은 출판사·저자 저작권 | 인용 메타데이터, DOI 확인 |
| 제외 | [PMC Open Access Subset](https://pmc.ncbi.nlm.nih.gov/tools/textmining/) | 가능 | 상업 이용 허용 묶음(CC0, CC BY, CC BY-SA, CC BY-ND)만 사용. 학습용으로는 변경 금지(ND)를 뺀 CC0·CC BY가 안전 | 아동 정신건강·발달 연구 원문 |
| 제외 | [ERIC API (미국 교육부 IES)](https://ies.ed.gov/blogs/2017/10/05/default) | 조건부 | 교육·아동발달 연구 검색에 유용. 초록 라이선스를 명시한 문서는 확인하지 못함 | 검색 도구로만 사용 권장 |
| 제외 | [CORE API](https://www.core.ac.uk/services/api) | 조건부 | 약관에 따라 상업적 이용 가능. 실제로는 [기관·기업용 유료 플랜(30일 무료 체험)](https://oai.core.ac.uk/resources/Flyer-API-Service.pdf)으로 운영 | 오픈액세스 원문 대량 수집(유료) |
| 제외 | [Semantic Scholar API](https://api.semanticscholar.org/license) | 불가 | ML 학습은 내부의 비상업적 연구·교육 목적으로만 허용. 상업적 이용은 별도 문의 | 별도 라이선스 없이는 사용 금지 |

## 해외: 아동·가족 통계와 보건 정보

국제 통계는 World Bank, OECD, UNICEF가 CC BY 계열이라 상업적으로 쓸 수 있습니다. WHO는 지표마다 라이선스가 다를 수 있어 확인이 필요합니다.

| 상태 | API | 판정 | 이용 조건 | 쓸 곳 |
| --- | --- | --- | --- | --- |
| 제외 | [World Bank Indicators API](https://datacatalog.worldbank.org/all-licenses) | 가능 | CC BY 4.0. 상업 이용 포함 어떤 목적으로든 사용 가능 | 국가별 아동·교육·빈곤 지표 |
| 제외 | [OECD Data Explorer API](https://www.oecd-ilibrary.org/en/about/oecd-open-by-default-policy.html) | 가능 | 2024년 7월 이후 콘텐츠는 기본 CC BY 4.0, 그 전 콘텐츠도 비슷한 조건으로 상업 이용 가능. [시간당 60회](https://www.oecd-ilibrary.org/en/data/insights/data-explainers/2024/09/OECD-DE-FAQ.html) 호출 제한 | Family Database, 아동 웰빙 지표 |
| 제외 | [UNICEF Data Warehouse SDMX API](https://data.unicef.org/sdmx-api-documentation/) | 가능 | [CC BY 3.0 IGO](https://data.unicef.org/data-for-action/unicef-indicators-on-the-state-of-children-and-women-now-100-percent-open-data-compliant/) | 아동·여성 상황 국제 비교 지표 |
| 제외 | [MedlinePlus Web Service](https://www.medlineplus.gov/about/developers/webservices) | 가능 | 연방정부가 만든 건강 주제 요약 등은 저작권 없음. [A.D.A.M. 의학백과 등은 저작권이 있어 제외](https://medlineplus.gov/copyright.html) | 아동 건강·발달 주제 설명 |
| 제외 | [WHO GHO / data.who.int](https://data.who.int/redirect-pages/footer/learn-more/terms-and-conditions) | 조건부 | 별도 표시가 없으면 CC BY 4.0. 하지만 일부 GHO 지표는 [CC BY-NC-SA 3.0 IGO](https://data360files.worldbank.org/data360-data/datasetmetadata/WHO_GHO.pdf)로 표시돼 지표별 확인 필요 | 아동 보건 지표 |
| 제외 | [CDC Content Services API](https://open.cdc.gov/apis.html) | 조건부 | tools.cdc.gov/api/v2에서 신디케이션 방식으로 제공. [가이드라인](https://tools.cdc.gov/) 준수, 제3자 이미지 제외 | 발달 이정표, 양육 정보 |

## 쓰면 안 되거나 특히 조심할 곳

아동 언어발달 말뭉치 TalkBank/CHILDES는 라이선스에서 LLM 같은 상업 제품에 쓰는 것을 명시적으로 막고 있습니다.

| 상태 | 대상 | 판정 | 이유 |
| --- | --- | --- | --- |
| 제외 | [TalkBank/CHILDES](https://talkbank.org/share/rules.html) | 불가 | CC BY-NC-SA. LLM을 포함한 상업 제품에 데이터 사용 금지 |
| 제외 | [Wikisource](https://wikisource.org/wiki/Wikisource:Copyright)·Wikiquote | 조건부 | 퍼블릭 도메인이거나 CC BY-SA. 대량 상업 이용은 영리기관용 [Wikimedia Enterprise API](https://meta.wikimedia.org/wiki/Wikimedia_Enterprise/FAQ)를 사용 |
| 제외 | 실제 상담 기록 | 불가 | 청소년상담1388 위기 상담 기록이 별도 동의 없이 AI 학습용으로 민간에 제공돼 [논란](https://newsis.com/view/NISX20261002_0003813165)이 됨. 상담 대화 원문은 학습에 넣지 않는 것이 맞음 |

## MCP 연동과 학습 방식 나누기

위 API는 모두 REST 방식이라 MCP 도구로 감싸면 됩니다. 참고할 수 있는 커뮤니티 구현으로 [공공데이터포털 MCP](https://glama.ai/mcp/servers/@ceami/opendata-mcp), [KOSIS MCP](https://pypi.org/project/vivory-mcp-kosis/), [AI Hub 데이터셋 검색 MCP](https://glama.ai/mcp/servers/ansua79/aihub-mcp), [OpenAlex MCP](https://github.com/oksure/openalex-research-mcp)가 있습니다. 상업용으로 가져다 쓸 때는 각 저장소의 라이선스를 확인하세요.

| 데이터 | 권장 방식 | 이유 |
| --- | --- | --- |
| 통계 (KOSIS, OECD, UNICEF 등) | MCP로 실시간 조회 | 숫자가 계속 바뀌어서 모델에 학습시키면 금방 낡음 |
| 학술 문헌 (OpenAlex CC BY, PMC 상업용 묶음) | 임베딩 RAG + QA를 만든 뒤 LoRA | 근거를 인용할 수 있음 |
| 공감 대화 (AI Hub 웰니스·감성대화) | LoRA로 SFT | 말투와 응대 방식을 학습시키는 데 맞음 |
| 인용문 (공유 만료저작물) | LLM 학습은 하지 말고 임베딩 검색만 | PDF에 원문 수정 금지, AI 생성문을 인용문처럼 보여주기 금지 원칙이 있음 |
| 아이 그림 | Qwen3.8-27B 멀티모달로 추측 | PDF가 심리 해석을 범위에서 빼서 HTP 같은 미술심리 데이터는 맞지 않음 |

**추가 주의**

- 만 14세 미만 아동의 데이터를 처리하려면 법정대리인 동의가 필요합니다.
- 이 문서는 법률 자문이 아닙니다. 약관은 바뀔 수 있으니 수집 직전에 각 API 상세 페이지의 ‘이용허락범위’를 다시 확인하고 법무 검토를 받으세요.

## 출처

- 첨부 문서: 261124\_AI 엔지니어 인턴 프로젝트 제안.pdf
- [공공데이터포털 이용정책](https://www.data.go.kr/ugs/selectPortalPolicyView.do)
- [공공누리 유형 안내 (한국저작권위원회)](https://www.copyright.or.kr/gov/nuri/guide/index.do)
- [KOSIS 공유서비스 소개](https://kosis.kr/openapi/introduce/introduce_01List.do)
- [Qwen3.8 공개 보도 (The Decoder)](https://the-decoder.com/alibabas-qwen-team-releases-qwen-3-8-models-with-open-weights-under-the-apache-2-0-license/)
- [Qwen3.8-27B 모델 카드](https://huggingface.co/Qwen/Qwen3.8-27B)
- [World Bank 데이터 이용약관](https://www.worldbank.org/en/about/legal/terms-of-use-for-datasets)
- [OpenAlex 라이선스 FAQ](https://docs.openalex.org/additional-help/faq)
- 그 밖의 출처는 각 표의 API명과 이용 조건 칸에 링크로 달아 두었습니다.
