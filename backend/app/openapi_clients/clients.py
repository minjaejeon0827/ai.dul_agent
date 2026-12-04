"""13개 공공 Open API 어댑터 — 각 기관 활용명세 기준.

근거 문서(사용자 제공):
    - 공공데이터포털 GW 방식 개발가이드: 호출 URL = https://apis.data.go.kr/{기관}/{서비스}/{상세기능},
      serviceKey 는 일반 인증키(Decoding) 사용.
    - 육아정책연구소 한국아동패널(getKorKcpsSurveyResp — _type, srvyId 필수), 영유아교육·보육패널
      (heightStats·weightStats·incomeStats·expenseStats·fatherWorkStats·motherWorkStats·kdstStats — _type).
    - 성평등가족부 청소년 상담 정신건강·학업진로(getYouthCnslCohortStts{Mtl,Goal}List — type),
      청소년상담복지센터(getTeenDscsnSrcnListV2 — type).
    - 한국청소년상담복지개발원 청소년1388(odcloud — page·perPage·returnType).
    - 한국저작권위원회 공유(만료)저작물(getTxtExpWrtgList·getImgExpWrtgList·getMtmdExpWrtgList — XML).
    - 법제처 국가법령정보 공유서비스 GW 활용가이드(2022-10-19): {law,admrul,ordin,trty,expc,detc,licbyl,lstrm}SearchList.do,
      target 고정값·query(기본 *) 필수, 응답 루트에 resultCode(02·03=인증실패).
    - 법제처 생활법령검색조회(open.easylaw.go.kr): 인증키는 요청 헤더 SERVICE-KEY, txtQuery 필수(검색분류목록 제외).
    - KOSIS 공유서비스 개발가이드: statisticsList.do — apiKey·vwCd·parentListId·format 필수, 오류 <err>/<errMsg>.
    - 커리어넷 Open API 이용매뉴얼 V4.1.2: jobs.json·juniorjobsinfo.json·getOpenApi(svcCode SCHOOL/MAJOR/COUNSEL/COSE)·
      inspct/openapi/v2/tests(apikey 소문자).

상세기능 경로는 ``DEFAULT_OPERATIONS`` 에 문서 값으로 넣어 두고, 기관이 경로를 바꾸면 환경변수
``OPENAPI_OPERATIONS``(JSON)로 덮어쓸 수 있게 했습니다.
"""

from __future__ import annotations

import re
from typing import Any, ClassVar

from app.core.errors import ServiceError
from app.openapi_clients.base import RESULT_ERRORS, SAFE_VALUE, OpenApiClient
from app.openapi_clients.xml_json import classify_result, extract_items, result_header

NUM = re.compile(r"^\d{1,4}$")
CODE = re.compile(r"^[A-Za-z0-9_\-]{1,40}$")
DATA_GO_KR = "https://apis.data.go.kr"

DEFAULT_OPERATIONS: dict[str, str | None] = {
    "kcps_survey": "getKorKcpsSurveyResp",            # B552655/KorKcpsSurveyResp
    "kececp_stats": "heightStats",                    # B552655/KorKececpStats (stat 파라미터로 7종 선택)
    "youth_mental": "getYouthCnslCohortSttsMtlList",  # 1383000/yhis/getYouthCnslCohortSttsMtlService
    "youth_goal": "getYouthCnslCohortSttsGoalList",   # 1383000/yhis/getYouthCnslCohortSttsGoalService
    "youth_center": "getTeenDscsnSrcnListV2",         # 1383000/gmis/teenDscsnSrcnServiceV2
    "copyright_text_list": "getTxtExpWrtgList",       # B552546/ShrWrtgService
    "law_search": "lawSearchList.do",                 # 1170000/law (target 별로 바뀜)
}


class DataGoKrClient(OpenApiClient):
    """공공데이터포털 게이트웨이 공통(serviceKey, pageNo, numOfRows, 결과형식 파라미터)."""

    service_path: str = ""
    op_name: str | None = None
    format_param: str | None = "type"  # 결과형식 파라미터 이름: type | _type | None(XML 전용)
    base_params: dict[str, re.Pattern[str]] = {"pageNo": NUM, "numOfRows": NUM}

    def operation_for(self, params: dict[str, str]) -> str:
        """호출할 상세기능 경로."""
        return self.operation(self.op_name) if self.op_name else ""

    def extra_query(self, params: dict[str, str]) -> dict[str, str]:
        """상세기능별 추가 쿼리(선택자 파라미터는 빼고 넘깁니다)."""
        return params

    def build_request(self, params: dict[str, str]) -> tuple[str, dict[str, str]]:
        op = self.operation_for(params)
        url = f"{DATA_GO_KR}/{self.service_path}" + (f"/{op}" if op else "")
        query = {"serviceKey": self.api_key, "pageNo": params.pop("pageNo", "1"),
                 "numOfRows": params.pop("numOfRows", "10")}
        if self.format_param:
            query[self.format_param] = "json"
        query.update(self.extra_query(params))
        return url, query


class KosisClient(OpenApiClient):
    """1. KOSIS 공유서비스 — 통계목록(statisticsList.do?method=getList)."""

    source, title = "kosis_list", "KOSIS 통계목록"
    license_note = "KOSIS 이용약관 제8조 상업적 활용 가능(국제통계 등 일부 제외)"
    allowed_params = {"vwCd": re.compile(r"^MT_[A-Z0-9_]{1,30}$"), "parentListId": CODE}
    # 개발가이드 1.4.2 오류메시지 유형
    ERR_KINDS: ClassVar[dict[str, str]] = {"10": "auth", "11": "auth", "20": "param", "21": "param", "30": "nodata", "31": "quota",
                 "40": "quota", "41": "quota", "42": "quota", "50": "error"}

    def build_request(self, params: dict[str, str]) -> tuple[str, dict[str, str]]:
        # parentListId 는 필수. 개발가이드 예제(R·Python)처럼 주제별 최상위 'A'(인구)를 기본값으로 둡니다.
        return "https://kosis.kr/openapi/statisticsList.do", {
            "method": "getList", "apiKey": self.api_key, "vwCd": params.get("vwCd", "MT_ZTITLE"),
            "parentListId": params.get("parentListId", "A"), "format": "json", "jsonVD": "Y"}

    def normalize(self, data: dict[str, Any]) -> tuple[list[dict], int | None]:
        node = data.get("error") if isinstance(data.get("error"), dict) else data  # XML <error> 형식도 처리
        if isinstance(node, dict) and "err" in node:
            code = str(node.get("err") or "").strip()
            message = node.get("errMsg") or ""
            if self.raise_for_result(code, message, self.ERR_KINDS.get(code) or classify_result(code, message)):
                return [], 0
        items = data.get("data", [])
        items = [i for i in items if isinstance(i, dict)] if isinstance(items, list) else []
        return items, len(items)


class KcpsSurveyClient(DataGoKrClient):
    """2. 육아정책연구소 한국아동패널 설문 응답(getKorKcpsSurveyResp)."""

    source, title, service_path, op_name = "kcps_survey", "한국아동패널 설문 응답", "B552655/KorKcpsSurveyResp", "kcps_survey"
    format_param = "_type"
    license_note = "이용허락범위 제한 없음"
    allowed_params = {**DataGoKrClient.base_params, "srvyId": CODE, "lclsfCd": CODE, "ctgryCd": CODE}


class KececpStatsClient(DataGoKrClient):
    """3. 육아정책연구소 한국영유아교육·보육패널 주요 통계(7개 상세기능)."""

    source, title, service_path, op_name = "kececp_stats", "영유아교육·보육패널 주요 통계", "B552655/KorKececpStats", "kececp_stats"
    format_param = "_type"
    license_note = "이용허락범위 제한 없음"
    STATS: ClassVar[dict[str, str]] = {"height": "heightStats", "weight": "weightStats", "income": "incomeStats", "expense": "expenseStats",
             "father_work": "fatherWorkStats", "mother_work": "motherWorkStats", "kdst": "kdstStats"}
    allowed_params = {**DataGoKrClient.base_params,
                      "stat": re.compile(r"^(height|weight|income|expense|father_work|mother_work|kdst)$")}

    def operation_for(self, params: dict[str, str]) -> str:
        stat = params.get("stat")
        return self.STATS[stat] if stat else super().operation_for(params)

    def extra_query(self, params: dict[str, str]) -> dict[str, str]:
        return {k: v for k, v in params.items() if k != "stat"}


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
        if "code" in data and "data" not in data:  # odcloud 오류 본문 {"code": -4, "msg": "..."}
            self.raise_for_result(data.get("code"), data.get("msg"))
        rows = data.get("data", [])
        return [r for r in rows if isinstance(r, dict)] if isinstance(rows, list) else [], data.get("totalCount")


class CopyrightExpiredClient(DataGoKrClient):
    """8. 한국저작권위원회 공유(만료)저작물 목록(텍스트·이미지·멀티미디어, XML 전용 → JSON 변환)."""

    source, title = "copyright_expired", "공유(만료)저작물 목록"
    service_path, op_name = "B552546/ShrWrtgService", "copyright_text_list"
    format_param = None  # XML 전용
    accept = "application/xml"
    license_note = "공공누리 제1유형 + 제3자 권리 포함 표시 — 저작자 사후 70년 경과 저작물 자유 이용"
    KINDS: ClassVar[dict[str, str]] = {"image": "getImgExpWrtgList", "multimedia": "getMtmdExpWrtgList"}
    allowed_params = {**DataGoKrClient.base_params, "kind": re.compile(r"^(text|image|multimedia)$"),
                      "authorNameKor": SAFE_VALUE, "writingName": SAFE_VALUE, "icnNo": CODE}

    def operation_for(self, params: dict[str, str]) -> str:
        kind = params.get("kind", "text")
        return self.KINDS[kind] if kind in self.KINDS else super().operation_for(params)

    def extra_query(self, params: dict[str, str]) -> dict[str, str]:
        return {k: v for k, v in params.items() if k != "kind"}


class CareerNetClient(OpenApiClient):
    """9. 커리어넷(한국직업능력연구원) — 직업백과·주니어 직업·학교·학과·상담사례·진로교육자료·진로심리검사 목록."""

    source, title = "careernet", "커리어넷 진로정보"
    license_note = "공공누리 제1유형(제3자 권리 포함 — 콘텐츠별 확인)"
    BASE = "https://www.career.go.kr"
    allowed_params = {
        "kind": re.compile(r"^(jobs|junior_jobs|job_info|school|major|counsel|edu_material|psych_tests)$"),
        "pageIndex": NUM, "perPage": NUM, "searchJobNm": SAFE_VALUE, "searchSchulNm": SAFE_VALUE,
        "searchTitle": SAFE_VALUE, "region": SAFE_VALUE,
        "gubun": re.compile(r"^(elem_list|midd_list|high_list|univ_list|seet_list|alte_list|[A-Z]\d{4})$"),
    }
    # 이용매뉴얼 V4.1.2: 진로교육자료는 COSE(구 EDU 아님). '직업정보'는 직업백과(jobs.json)로 개편됨.
    SVC_CODES: ClassVar[dict[str, str]] = {"school": "SCHOOL", "major": "MAJOR", "counsel": "COUNSEL", "edu_material": "COSE"}
    DEFAULT_GUBUN: ClassVar[dict[str, str]] = {"school": "high_list", "major": "univ_list"}

    def build_request(self, params: dict[str, str]) -> tuple[str, dict[str, str]]:
        kind = params.get("kind", "jobs")
        if kind in ("jobs", "job_info", "junior_jobs"):
            path = "juniorjobsinfo.json" if kind == "junior_jobs" else "jobs.json"
            query = {"apiKey": self.api_key, "pageIndex": params.get("pageIndex", "1")}
            if params.get("searchJobNm"):
                query["searchJobNm"] = params["searchJobNm"]
            return f"{self.BASE}/cnet/front/openapi/{path}", query
        if kind == "psych_tests":
            return f"{self.BASE}/inspct/openapi/v2/tests", {"apikey": self.api_key}  # inspct 는 소문자 apikey
        query = {"apiKey": self.api_key, "svcType": "api", "svcCode": self.SVC_CODES[kind], "contentType": "json",
                 "thisPage": params.get("pageIndex", "1"), "perPage": params.get("perPage", "10")}
        gubun = params.get("gubun") or self.DEFAULT_GUBUN.get(kind)
        if gubun:
            query["gubun"] = gubun
        for key in ("searchSchulNm", "searchTitle", "region"):
            if params.get(key):
                query[key] = params[key]
        return f"{self.BASE}/cnet/openapi/getOpenApi", query

    def normalize(self, data: dict[str, Any]) -> tuple[list[dict], int | None]:
        # 오류 형식 3가지: v1 {SUCC_YN:N, ERROR_REASON}, v2 {success:N, message}, getOpenApi <result><content><code 음수>
        for flag, reason in (("SUCC_YN", "ERROR_REASON"), ("success", "message")):
            if str(data.get(flag, "Y")).upper() == "N":
                self.raise_for_result("N", data.get(reason) or "요청 실패")
        result = data.get("result")
        content = result.get("content") if isinstance(result, dict) else None
        if isinstance(content, dict) and "code" in content:
            code = str(content.get("code")).strip()
            if code.lstrip("-").isdigit() and int(code) < 0:
                self.raise_for_result(code, content.get("message") or "요청 실패")
        if isinstance(data.get("jobs"), list):
            jobs = [j for j in data["jobs"] if isinstance(j, dict)]
            count = data.get("count")
            return jobs, int(str(count)) if str(count or "").isdigit() else len(jobs)
        if isinstance(result, list):  # v2 tests: {"result": [[...]]}
            flat = [x for group in result for x in (group if isinstance(group, list) else [group])]
            items = [i for i in flat if isinstance(i, dict)]
            return items, len(items)
        if isinstance(data.get("RESULT"), list):
            items = [i for i in data["RESULT"] if isinstance(i, dict)]
            return items, len(items)
        search = data.get("dataSearch")
        if isinstance(search, dict):
            rows = search.get("content", [])
            rows = [rows] if isinstance(rows, dict) else rows
            items = [r for r in rows if isinstance(r, dict)] if isinstance(rows, list) else []
            total = items[0].get("totalCount") if items else 0
            return items, int(str(total)) if str(total or "").isdigit() else len(items)
        items, total, _ = extract_items(data)
        return items, total


class LawSearchClient(DataGoKrClient):
    """10. 법제처 국가법령정보 공유서비스 — 법령·행정규칙·자치법규·조약·해석례·헌재결정례·별표서식·법령용어 목록."""

    source, title = "law_search", "국가법령정보 목록 조회"
    service_path, op_name = "1170000/law", "law_search"
    format_param = None  # XML 전용
    accept = "application/xml"
    license_note = "법령은 저작권법 제7조 보호 대상 아님"
    TARGET_OPS: ClassVar[dict[str, str]] = {"law": "lawSearchList.do", "admrul": "admrulSearchList.do", "ordin": "ordinSearchList.do",
                  "trty": "trtySearchList.do", "expc": "expcSearchList.do", "detc": "detcSearchList.do",
                  "licbyl": "licbylSearchList.do", "lstrm": "lstrmSearchList.do"}
    allowed_params = {**DataGoKrClient.base_params, "query": SAFE_VALUE,
                      "target": re.compile(r"^(law|admrul|ordin|trty|expc|detc|licbyl|lstrm)$")}
    # 활용가이드 '2. OpenAPI 에러 코드정리'
    RESULT_KINDS: ClassVar[dict[str, str]] = {"01": "param", "02": "auth", "03": "auth", "09": "error", "99": "error"}
    META: ClassVar[set[str]] = {"target", "키워드", "section", "totalCnt", "page", "numOfRows", "resultCode", "resultMsg"}

    def operation_for(self, params: dict[str, str]) -> str:
        target = params.get("target", "law")
        return super().operation_for(params) if target == "law" else self.TARGET_OPS[target]

    def extra_query(self, params: dict[str, str]) -> dict[str, str]:
        return {"target": params.get("target", "law"), "query": params.get("query", "*")}

    def normalize(self, data: dict[str, Any]) -> tuple[list[dict], int | None]:
        root = next(iter(data.values())) if len(data) == 1 and isinstance(next(iter(data.values())), dict) else data
        if not isinstance(root, dict) or "response" in root or "header" in root:
            return super().normalize(data)  # 표준 형식으로 올 때
        code, message = result_header(data)
        if code not in (None, "", "00"):
            key = str(code).strip().zfill(2)
            if self.raise_for_result(code, message, self.RESULT_KINDS.get(key) or classify_result(code, message)):
                return [], 0
        items: list[dict] = []
        for key, value in root.items():
            if key in self.META or key.startswith("@"):
                continue
            for row in value if isinstance(value, list) else [value]:
                if isinstance(row, dict):
                    items.append({"kind": key, **row})
        total = root.get("totalCnt")
        return items, int(str(total)) if str(total or "").isdigit() else len(items)


class EasyLawClient(OpenApiClient):
    """법제처 생활법령검색조회(open.easylaw.go.kr) 공통 — 인증키는 요청 헤더 SERVICE-KEY."""

    BASE = "https://open.easylaw.go.kr/api/lifelawsearch"
    PATHS: ClassVar[dict[str, str]] = {"group": "getSearchGroupList.do", "keyword": "getSearchAllKeywordList.do",
             "group_area": "getSearchGroupAreaList.do", "qna_law": "getMaskMAnswerLawNameList.do"}
    license_note = "생활법령정보 영리 목적 포함 자유 활용"
    fixed_kind: str | None = None
    allowed_params: dict[str, re.Pattern[str]] = {"txtQuery": SAFE_VALUE, "pageNo": NUM, "numOfRows": NUM}

    def kind_of(self, params: dict[str, str]) -> str:
        """호출할 상세기능 종류."""
        return self.fixed_kind or params.get("kind", "keyword")

    def build_headers(self) -> dict[str, str]:
        return {"SERVICE-KEY": self.api_key}

    def build_request(self, params: dict[str, str]) -> tuple[str, dict[str, str]]:
        kind = self.kind_of(params)
        query = {"pageNo": params.get("pageNo", "1"), "numOfRows": params.get("numOfRows", "10"), "type": "json"}
        if kind != "group":
            if not params.get("txtQuery"):
                raise ServiceError(422, "PARAM_REQUIRED", "txtQuery(검색어)는 필수예요.")
            query["txtQuery"] = params["txtQuery"]
        if kind == "keyword":
            query.update({k: v for k, v in params.items() if k.startswith("chkClsno")})
        return f"{self.BASE}/{self.PATHS[kind]}", query

    def normalize(self, data: dict[str, Any]) -> tuple[list[dict], int | None]:
        items, total = super().normalize(data)
        flat: list[dict] = []
        for item in items:
            groups = [k for k in item if k.endswith("ListItems")]
            if not groups:
                flat.append(item)
                continue
            # 키워드통합검색: item[0] 아래 분류별 목록(값이 없으면 빈 문자열)을 한 줄 목록으로 펼칩니다.
            for group in groups:
                node = item[group]
                rows = node.get(group[:-1]) if isinstance(node, dict) else None
                for row in rows if isinstance(rows, list) else [rows]:
                    if isinstance(row, dict):
                        flat.append({"category": group[: -len("ListItems")], **row})
        return flat, total


class EasyLawSearchClient(EasyLawClient):
    """11. 생활법령 검색 — 키워드통합검색(keyword, 기본)·검색분류목록(group)."""

    source, title = "easylaw_search", "생활법령 검색"
    allowed_params = {**EasyLawClient.allowed_params, "kind": re.compile(r"^(group|keyword|group_area|qna_law)$"),
                      **{f"chkClsno{i}": re.compile(r"^\d{1,4}$") for i in range(1, 18)}}


class ManyAskClient(EasyLawClient):
    """12. 생활법령 백문백답 법령명 검색(getMaskMAnswerLawNameList.do)."""

    source, title, fixed_kind = "lifelaw_qna", "생활법령 백문백답 법령명 검색", "qna_law"


class LifeLawInfoClient(EasyLawClient):
    """13. 생활법령 분류검색 목록(getSearchGroupAreaList.do)."""

    source, title, fixed_kind = "lifelaw_info", "생활법령 분류검색 목록", "group_area"


ALL_CLIENTS: tuple[type[OpenApiClient], ...] = (
    KosisClient, KcpsSurveyClient, KececpStatsClient, YouthMentalClient, YouthGoalClient, YouthCenterClient,
    Youth1388Client, CopyrightExpiredClient, CareerNetClient, LawSearchClient, EasyLawSearchClient, ManyAskClient,
    LifeLawInfoClient,
)

__all__ = ["ALL_CLIENTS", "DEFAULT_OPERATIONS", "RESULT_ERRORS", "EasyLawClient"]
