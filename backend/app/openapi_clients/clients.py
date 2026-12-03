"""13개 공공 Open API 어댑터.

상세기능(operation) 경로를 공공데이터포털 화면에서 확인할 수 없는 API 는 ``DEFAULT_OPERATIONS`` 를 None 으로 두고,
활용신청 후 '활용명세'에서 확인한 경로를 환경변수 ``OPENAPI_OPERATIONS`` (JSON)로 넣도록 했습니다.
(추측한 경로로 호출해 엉뚱한 오류를 만드는 대신, 설정 누락을 명확한 503 으로 알립니다.)

이용 조건 요약은 첨부 문서 「아동가족학·심리·발달 AI 에이전트용 상업 이용 가능 Open API 정리」 기준입니다.
"""

from __future__ import annotations

import re
from typing import Any

from app.openapi_clients.base import SAFE_VALUE, OpenApiClient
from app.openapi_clients.xml_json import extract_items

NUM = re.compile(r"^\d{1,4}$")
CODE = re.compile(r"^[A-Za-z0-9_]{1,40}$")
DATA_GO_KR = "https://apis.data.go.kr"

# None = 활용명세 확인 후 설정 필요, "" = 호출 주소 자체가 상세기능(추가 경로 없음)
DEFAULT_OPERATIONS: dict[str, str | None] = {
    "kcps_survey": None,              # B552655/KorKcpsSurveyResp/<operation>
    "kececp_stats": None,             # B552655/KorKececpStats/<operation>
    "youth_mental": "",               # 1383000/yhis/getYouthCnslCohortSttsMtlService
    "youth_goal": "",                 # 1383000/yhis/getYouthCnslCohortSttsGoalService
    "youth_center": "",               # 1383000/gmis/teenDscsnSrcnServiceV2
    "copyright_text_list": None,      # B552546/ShrWrtgService/<텍스트만료저작물목록 조회>
    "law_search": "lawSearchList.do", # 1170000/law/<operation> — 활용명세로 재확인 권장
    "qna_list": None,                 # 1170000/ManyAskManyAnswerService/<operation>
    "lifelaw_info": None,             # 1170000/LifeLawInfoService/<operation>
}


class DataGoKrClient(OpenApiClient):
    """공공데이터포털 게이트웨이 공통 처리(serviceKey, pageNo, numOfRows, type=json)."""

    service_path: str = ""
    op_name: str | None = None
    base_params: dict[str, re.Pattern[str]] = {"pageNo": NUM, "numOfRows": NUM}

    def build_request(self, params: dict[str, str]) -> tuple[str, dict[str, str]]:
        op = self.operation(self.op_name) if self.op_name else ""
        url = f"{DATA_GO_KR}/{self.service_path}" + (f"/{op}" if op else "")
        query = {"serviceKey": self.api_key, "pageNo": params.pop("pageNo", "1"),
                 "numOfRows": params.pop("numOfRows", "10"), "type": "json", **params}
        return url, query


class KosisClient(OpenApiClient):
    """1. KOSIS 공유서비스 — 통계 목록."""

    source, title = "kosis_list", "KOSIS 통계목록"
    license_note = "KOSIS 이용약관 제8조 상업적 활용 가능(국제통계 등 일부 제외)"
    allowed_params = {"vwCd": CODE, "parentListId": CODE}

    def build_request(self, params: dict[str, str]) -> tuple[str, dict[str, str]]:
        return "https://kosis.kr/openapi/statisticsList.do", {
            "method": "getList", "apiKey": self.api_key, "vwCd": params.get("vwCd", "MT_ZTITLE"),
            "parentListId": params.get("parentListId", ""), "format": "json", "jsonVD": "Y"}

    def normalize(self, data: dict[str, Any]) -> tuple[list[dict], int | None]:
        if "err" in data:
            from app.core.errors import ServiceError

            detail = re.sub(r"[<>\x00-\x1f]", "", str(data.get("errMsg", "")))[:80]
            raise ServiceError(502, "UPSTREAM_ERROR", f"KOSIS 오류 {data.get('err')} {self._mask(detail)}".strip())
        items = data.get("data", [])
        return [i for i in items if isinstance(i, dict)], len(items)


class KcpsSurveyClient(DataGoKrClient):
    """2. 육아정책연구소 한국아동패널 설문 응답."""

    source, title, service_path, op_name = "kcps_survey", "한국아동패널 설문 응답", "B552655/KorKcpsSurveyResp", "kcps_survey"
    license_note = "이용허락범위 제한 없음"
    allowed_params = {**DataGoKrClient.base_params}


class KececpStatsClient(DataGoKrClient):
    """3. 육아정책연구소 한국영유아교육·보육패널 주요 통계."""

    source, title, service_path, op_name = "kececp_stats", "영유아교육·보육패널 주요 통계", "B552655/KorKececpStats", "kececp_stats"
    license_note = "이용허락범위 제한 없음"
    allowed_params = {**DataGoKrClient.base_params}


class YouthMentalClient(DataGoKrClient):
    """4. 청소년 상담 청소년상태별 정신건강 문제 현황."""

    source, title = "youth_mental", "청소년 상담 정신건강 문제 현황"
    service_path, op_name = "1383000/yhis/getYouthCnslCohortSttsMtlService", "youth_mental"
    license_note = "이용허락범위 제한 없음"
    allowed_params = {**DataGoKrClient.base_params, "xIdx": NUM, "yIdx": NUM}


class YouthGoalClient(DataGoKrClient):
    """5. 청소년 상담 청소년상태별 학업 및 진로 문제 현황."""

    source, title = "youth_goal", "청소년 상담 학업·진로 문제 현황"
    service_path, op_name = "1383000/yhis/getYouthCnslCohortSttsGoalService", "youth_goal"
    license_note = "이용허락범위 제한 없음"
    allowed_params = {**DataGoKrClient.base_params, "xIdx": NUM, "yIdx": NUM}


class YouthCenterClient(DataGoKrClient):
    """6. 청소년상담복지센터 — 위기 상황 시 기관 연결 도구."""

    source, title = "youth_center", "청소년상담복지센터"
    service_path, op_name = "1383000/gmis/teenDscsnSrcnServiceV2", "youth_center"
    license_note = "무료, 개발·운영 자동승인"
    allowed_params = {**DataGoKrClient.base_params, "cnterNm": SAFE_VALUE, "ctpvNm": SAFE_VALUE, "sggNm": SAFE_VALUE}


class Youth1388Client(OpenApiClient):
    """7. 청소년1388 게시판·댓글상담 이용자 문제상태 현황(odcloud)."""

    source, title = "youth1388", "청소년1388 이용자 문제상태 현황"
    license_note = "이용허락범위 제한 없음(파일데이터 API 자동변환)"
    allowed_params = {"page": NUM, "perPage": NUM}
    path = "15153570/v1/uddi:5ef83793-8dfd-4867-b171-9dda30d91e53"

    def build_request(self, params: dict[str, str]) -> tuple[str, dict[str, str]]:
        return f"https://api.odcloud.kr/api/{self.path}", {
            "page": params.get("page", "1"), "perPage": params.get("perPage", "10"),
            "serviceKey": self.api_key, "returnType": "JSON"}

    def normalize(self, data: dict[str, Any]) -> tuple[list[dict], int | None]:
        return list(data.get("data", [])), data.get("totalCount")


class CopyrightExpiredClient(DataGoKrClient):
    """8. 한국저작권위원회 공유(만료)저작물 — 인용문 후보 수집(XML 전용 → JSON 변환)."""

    source, title = "copyright_expired", "공유(만료)저작물 텍스트 목록"
    service_path, op_name = "B552546/ShrWrtgService", "copyright_text_list"
    license_note = "공공누리 제1유형 + 제3자 권리 포함 표시 — 저작자 사후 70년 경과 저작물 자유 이용"
    allowed_params = {**DataGoKrClient.base_params, "authorNameKor": SAFE_VALUE, "writingName": SAFE_VALUE}

    def build_request(self, params: dict[str, str]) -> tuple[str, dict[str, str]]:
        url, query = super().build_request(params)
        query.pop("type", None)  # XML 전용 API
        return url, query


class CareerNetClient(OpenApiClient):
    """9. 커리어넷(한국직업능력연구원) — 직업백과·주니어 직업·학과·학교·상담사례·진로심리검사 목록."""

    source, title = "careernet", "커리어넷 진로정보"
    license_note = "공공누리 제1유형(제3자 권리 포함 — 콘텐츠별 확인)"
    allowed_params = {"kind": re.compile(r"^(jobs|junior_jobs|job_info|school|major|counsel|edu_material|psych_tests)$"),
                      "pageIndex": NUM, "searchJobNm": SAFE_VALUE, "gubun": CODE}
    SVC_CODES = {"job_info": "JOB", "school": "SCHOOL", "major": "MAJOR", "counsel": "COUNSEL", "edu_material": "EDU"}

    def build_request(self, params: dict[str, str]) -> tuple[str, dict[str, str]]:
        kind = params.get("kind", "jobs")
        base = "https://www.career.go.kr"
        if kind == "jobs":
            q = {"apiKey": self.api_key, "pageIndex": params.get("pageIndex", "1")}
            if params.get("searchJobNm"):
                q["searchJobNm"] = params["searchJobNm"]
            return f"{base}/cnet/front/openapi/jobs.json", q
        if kind == "junior_jobs":
            return f"{base}/cnet/front/openapi/juniorjobsinfo.json", {"apiKey": self.api_key}
        if kind == "psych_tests":
            return f"{base}/inspct/openapi/v2/tests", {"apikey": self.api_key}
        query = {"apiKey": self.api_key, "svcType": "api", "svcCode": self.SVC_CODES[kind], "contentType": "json",
                 "thisPage": params.get("pageIndex", "1"), "perPage": "10"}
        if params.get("gubun"):
            query["gubun"] = params["gubun"]
        return f"{base}/cnet/openapi/getOpenApi", query

    def normalize(self, data: dict[str, Any]) -> tuple[list[dict], int | None]:
        for key in ("jobs", "data", "result", "dataSearch"):
            node = data.get(key)
            if isinstance(node, dict) and "content" in node:
                node = node["content"]
            if isinstance(node, list):
                return [i for i in node if isinstance(i, dict)], len(node)
        items, total, _ = extract_items(data)
        return items, total


class LawSearchClient(DataGoKrClient):
    """10. 법제처 국가법령정보 공유서비스 — 아동복지법·청소년보호법 등 법령 검색."""

    source, title = "law_search", "국가법령정보 법령 검색"
    service_path, op_name = "1170000/law", "law_search"
    license_note = "법령은 저작권법 제7조 보호 대상 아님"
    allowed_params = {**DataGoKrClient.base_params, "query": SAFE_VALUE, "target": re.compile(r"^(law|admrul|ordin)$")}

    def build_request(self, params: dict[str, str]) -> tuple[str, dict[str, str]]:
        params.setdefault("target", "law")
        return super().build_request(params)


class EasyLawSearchClient(OpenApiClient):
    """11. 법제처 생활법령 검색(open.easylaw.go.kr) — 사용자가 제공한 4개 엔드포인트."""

    source, title = "easylaw_search", "생활법령 검색"
    license_note = "생활법령정보 영리 목적 포함 자유 활용"
    allowed_params = {"kind": re.compile(r"^(group|keyword|group_area|qna_law)$"), "txtQuery": SAFE_VALUE,
                      "pageNo": NUM, "numOfRows": NUM}
    PATHS = {"group": "getSearchGroupList.do", "keyword": "getSearchAllKeywordList.do",
             "group_area": "getSearchGroupAreaList.do", "qna_law": "getMaskMAnswerLawNameList.do"}

    def build_request(self, params: dict[str, str]) -> tuple[str, dict[str, str]]:
        kind = params.get("kind", "keyword")
        query = {"pageNo": params.get("pageNo", "1"), "numOfRows": params.get("numOfRows", "10"), "type": "json"}
        if kind != "group":
            query["txtQuery"] = params.get("txtQuery", "")
        if self.api_key and self.api_key != "public":
            query["apiKey"] = self.api_key
        return f"https://open.easylaw.go.kr/api/lifelawsearch/{self.PATHS[kind]}", query


class ManyAskClient(DataGoKrClient):
    """12. 법제처 생활법령 백문백답 서비스(GW)."""

    source, title = "lifelaw_qna", "생활법령 백문백답"
    service_path, op_name = "1170000/ManyAskManyAnswerService", "qna_list"
    license_note = "생활법령정보 영리 목적 포함 자유 활용"
    allowed_params = {**DataGoKrClient.base_params, "searchWord": SAFE_VALUE}


class LifeLawInfoClient(DataGoKrClient):
    """13. 법제처 생활법령 정보조회 서비스(GW)."""

    source, title = "lifelaw_info", "생활법령 정보조회"
    service_path, op_name = "1170000/LifeLawInfoService", "lifelaw_info"
    license_note = "생활법령정보 영리 목적 포함 자유 활용"
    allowed_params = {**DataGoKrClient.base_params, "searchWord": SAFE_VALUE}


ALL_CLIENTS: tuple[type[OpenApiClient], ...] = (
    KosisClient, KcpsSurveyClient, KececpStatsClient, YouthMentalClient, YouthGoalClient, YouthCenterClient,
    Youth1388Client, CopyrightExpiredClient, CareerNetClient, LawSearchClient, EasyLawSearchClient, ManyAskClient,
    LifeLawInfoClient,
)
