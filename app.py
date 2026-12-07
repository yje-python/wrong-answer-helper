
import os
import re
from datetime import datetime
from zoneinfo import ZoneInfo

import requests
import streamlit as st
from dotenv import load_dotenv


# ==========================================
# 1. 기본 설정
# ==========================================

load_dotenv(override=True)

load_dotenv(override=True)

try:
    NOTION_TOKEN = st.secrets["NOTION_TOKEN"]
    DATABASE_ID = st.secrets["NOTION_DATABASE_ID"]

except (FileNotFoundError, KeyError):
    NOTION_TOKEN = os.getenv("NOTION_TOKEN", "")
    DATABASE_ID = os.getenv("NOTION_DATABASE_ID", "")

NOTION_VERSION = "2026-03-11"
BASE_URL = "https://api.notion.com/v1"

ROUND_PROPERTY = "회차"
SCORE_PROPERTY = "점수"
DATE_PROPERTY = "응시일"

SUBJECTS = [
    {
        "name": "1과목(1~20)",
        "min": 1,
        "max": 20
    },
    {
        "name": "2과목(21~40)",
        "min": 21,
        "max": 40
    },
    {
        "name": "3과목(41~60)",
        "min": 41,
        "max": 60
    }
]

HEADERS = {
    "Authorization": f"Bearer {NOTION_TOKEN}",
    "Notion-Version": NOTION_VERSION,
    "Content-Type": "application/json"
}


# ==========================================
# 2. API 요청 공통 함수
# ==========================================

def notion_request(method, endpoint, payload=None):

    response = requests.request(
        method=method,
        url=f"{BASE_URL}{endpoint}",
        headers=HEADERS,
        json=payload,
        timeout=30
    )

    if not response.ok:
        try:
            error = response.json()
            message = error.get("message", response.text)
        except ValueError:
            message = response.text

        raise Exception(
            f"Notion API 오류 ({response.status_code}): {message}"
        )

    if response.status_code == 204:
        return {}

    return response.json()


# ==========================================
# 3. 데이터베이스 ID로 데이터 소스 ID 조회
# ==========================================

@st.cache_resource
def get_data_source_id():

    database = notion_request(
        "GET",
        f"/databases/{DATABASE_ID}"
    )

    sources = database.get("data_sources", [])

    if not sources:
        raise Exception(
            "데이터 소스를 찾을 수 없습니다. "
            "데이터베이스 연결 권한을 확인해 주세요."
        )

    if len(sources) > 1:
        raise Exception(
            "데이터 소스가 여러 개입니다. "
            "사용할 데이터 소스를 별도로 지정해야 합니다."
        )

    return sources[0]["id"]


# ==========================================
# 4. 데이터베이스 속성 확인
# ==========================================

@st.cache_resource
def get_database_schema():

    data_source_id = get_data_source_id()

    result = notion_request(
        "GET",
        f"/data_sources/{data_source_id}"
    )

    return result["properties"]


def validate_schema():

    schema = get_database_schema()

    # 회차 속성 확인
    if ROUND_PROPERTY not in schema:
        raise Exception(
            f"'{ROUND_PROPERTY}' 속성을 찾을 수 없습니다."
        )

    # 회차가 제목인지 텍스트인지 확인
    round_type = schema[ROUND_PROPERTY]["type"]

    if round_type not in ["title", "rich_text"]:
        raise Exception(
            "'회차' 속성은 제목 또는 텍스트 유형이어야 합니다."
        )

    # 별도 제목 속성 확인
    if round_type != "title":

        title_exists = any(
            prop["type"] == "title"
            for prop in schema.values()
        )

        if not title_exists:
            raise Exception(
                "데이터베이스에 제목 속성이 없습니다."
            )

    # 점수 속성 확인
    if (
        SCORE_PROPERTY not in schema
        or schema[SCORE_PROPERTY]["type"] != "rich_text"
    ):
        raise Exception(
            "'점수' 속성을 텍스트 유형으로 설정해 주세요."
        )

    # 응시일 속성 확인
    if DATE_PROPERTY not in schema:
        raise Exception(
            "'응시일' 속성을 찾을 수 없습니다."
        )

    if schema[DATE_PROPERTY]["type"] not in [
        "date",
        "created_time"
    ]:
        raise Exception(
            "'응시일' 속성을 날짜 또는 생성 일시 유형으로 설정해 주세요."
        )

    # 과목별 다중 선택 옵션 확인
    for subject in SUBJECTS:

        name = subject["name"]

        if name not in schema:
            raise Exception(
                f"'{name}' 속성을 찾을 수 없습니다."
            )

        if schema[name]["type"] != "multi_select":
            raise Exception(
                f"'{name}' 속성은 다중 선택이어야 합니다."
            )

    return schema


# ==========================================
# 5. 오답 번호 입력값 처리
# ==========================================

def parse_answers(value, minimum, maximum):

    if not value.strip():
        return []

    tokens = re.split(r"[,，\s]+", value.strip())

    try:
        numbers = [int(token) for token in tokens if token]
    except ValueError:
        raise ValueError(
            "오답 번호는 숫자만 입력해 주세요."
        )

    if len(numbers) != len(set(numbers)):
        raise ValueError(
            "중복된 오답 번호가 있습니다."
        )

    for number in numbers:

        if number < minimum or number > maximum:
            raise ValueError(
                f"오답 번호는 {minimum}~{maximum} 사이여야 합니다."
            )

    return sorted(numbers)


# ==========================================
# 6. 점수 계산
# ==========================================

def calculate_score(answers):

    return 100 - len(answers) * 5


def calculate_all_scores(subject_answers):

    scores = [
        calculate_score(answers)
        for answers in subject_answers
    ]

    return scores


# ==========================================
# 7. Notion 페이지 본문 생성
# ==========================================

def create_blocks(subject_answers):

    blocks = []

    for subject, answers in zip(
        SUBJECTS,
        subject_answers
    ):

        # 과목 제목: H1
        blocks.append({
            "object": "block",
            "type": "heading_1",
            "heading_1": {
                "rich_text": [
                    {
                        "type": "text",
                        "text": {
                            "content": subject["name"].split("(")[0]
                        }
                    }
                ]
            }
        })

        # 오답이 없는 경우
        if not answers:

            blocks.append({
                "object": "block",
                "type": "paragraph",
                "paragraph": {
                    "rich_text": [
                        {
                            "type": "text",
                            "text": {
                                "content": "오답 없음"
                            }
                        }
                    ]
                }
            })

            continue

        # 오답 번호별 H3 + 빈 문단
        for number in answers:

            # H3 제목
            blocks.append({
                "object": "block",
                "type": "heading_3",
                "heading_3": {
                    "rich_text": [
                        {
                            "type": "text",
                            "text": {
                                "content": f"{number}번"
                            }
                        }
                    ]
                }
            })

            # 빈 문단
            blocks.append({
                "object": "block",
                "type": "paragraph",
                "paragraph": {
                    "rich_text": []
                }
            })

    return blocks


# ==========================================
# 8. 본문 블록 분할 전송
# ==========================================

def append_blocks(page_id, blocks):

    # Notion API는 한 번에 최대 100개 블록 처리
    for start in range(0, len(blocks), 100):

        chunk = blocks[start:start + 100]

        notion_request(
            "PATCH",
            f"/blocks/{page_id}/children",
            {
                "children": chunk
            }
        )


# ==========================================
# 9. 데이터베이스 페이지 생성
# ==========================================

def save_to_notion(round_name, subject_answers):

    schema = validate_schema()

    data_source_id = get_data_source_id()

    scores = calculate_all_scores(subject_answers)

    # 점수 문자열
    score_text = "/".join(
        str(score) for score in scores
    )

    # 현재 한국 시간
    now = datetime.now(
        ZoneInfo("Asia/Seoul")
    ).isoformat(timespec="seconds")

    properties = {}

    # 회차 속성
    if schema[ROUND_PROPERTY]["type"] == "title":

        properties[ROUND_PROPERTY] = {
            "title": [
                {
                    "text": {
                        "content": round_name
                    }
                }
            ]
        }

    else:

        properties[ROUND_PROPERTY] = {
            "rich_text": [
                {
                    "text": {
                        "content": round_name
                    }
                }
            ]
        }

        # 별도의 제목 속성 자동 확인
        title_property = next(
            name
            for name, prop in schema.items()
            if prop["type"] == "title"
        )

        properties[title_property] = {
            "title": [
                {
                    "text": {
                        "content": round_name
                    }
                }
            ]
        }

    # 점수 저장
    properties[SCORE_PROPERTY] = {
        "rich_text": [
            {
                "text": {
                    "content": score_text
                }
            }
        ]
    }

    # 응시일 저장
    if schema[DATE_PROPERTY]["type"] == "date":

        properties[DATE_PROPERTY] = {
            "date": {
                "start": now
            }
        }

    # 과목별 오답 번호 저장
    for subject, answers in zip(
        SUBJECTS,
        subject_answers
    ):

        property_name = subject["name"]

        # 기존 다중 선택 옵션 확인
        existing_options = {
            option["name"]
            for option in schema[property_name][
                "multi_select"
            ]["options"]
        }

        for number in answers:

            if str(number) not in existing_options:
                raise Exception(
                    f"{property_name}에 "
                    f"'{number}' 선택지가 없습니다."
                )

        properties[property_name] = {
            "multi_select": [
                {
                    "name": str(number)
                }
                for number in answers
            ]
        }

    # 데이터베이스에 페이지 생성
    page = notion_request(
        "POST",
        "/pages",
        {
            "parent": {
                "type": "data_source_id",
                "data_source_id": data_source_id
            },
            "properties": properties
        }
    )

    page_id = page["id"]

    # 상세 오답노트 본문 생성
    blocks = create_blocks(subject_answers)

    append_blocks(page_id, blocks)

    return {
        "url": page["url"],
        "scores": scores,
        "score_text": score_text,
        "page_id": page_id
    }


# ==========================================
# 10. Streamlit 대시보드
# ==========================================

st.set_page_config(
    page_title="노션 오답노트 템플릿 생성기",
    page_icon="📝",
    layout="centered"
)

st.markdown(
    """
    <div style="display: flex; align-items: center; gap: 12px;">
        <img src="https://upload.wikimedia.org/wikipedia/commons/4/45/Notion_app_logo.png"
             width="40"
             height="40">
        <h1 style="margin: 0;">노션 오답노트 템플릿 생성기</h1>
    </div>
    """,
    unsafe_allow_html=True
)
st.caption(
    "회차와 과목별 오답 번호를 입력하면 "
    "Notion에 자동으로 저장됩니다."
)

st.divider()

with st.form("wrong_answer_form", clear_on_submit=True):

    # 회차 입력
    round_name = st.text_input(
        "회차",
        placeholder="예: 2017_1회"
    )

    st.divider()

    # 과목별 오답 입력
    inputs = []

    for subject in SUBJECTS:

        st.subheader(subject["name"])

        value = st.text_input(
            "오답 번호",
            placeholder=(
                f"예: {subject['min']}, "
                f"{subject['min'] + 2}, "
                f"{subject['min'] + 5}"
            ),
            key=subject["name"]
        )

        inputs.append(value)

    st.divider()
    st.markdown(
        """
        <style>
        div.stFormSubmitButton > button {
            background-color: #000000;
            color: #FFFFFF;
            font-size: 18px;
            font-weight: 700;
            border: 1px solid #000000;
            border-radius: 8px;
        }

        div.stFormSubmitButton > button:hover {
            background-color: #333333;
            color: #FFFFFF;
            border-color: #333333;
        }
        </style>
        """,
        unsafe_allow_html=True
    )
    submitted = st.form_submit_button(
        "Notion에 저장",
        type="primary",
        use_container_width=True
    )


# ==========================================
# 11. 저장 실행
# ==========================================

if submitted:

    try:

        if not NOTION_TOKEN or not DATABASE_ID:
            raise ValueError(
                ".env 파일의 API 키와 데이터베이스 ID를 확인해 주세요."
            )

        # 회차 입력값 처리
        round_name = round_name.strip()

        if not round_name:
            raise ValueError("회차를 입력해 주세요.")

        # 오답 번호 검증
        subject_answers = []

        for subject, value in zip(SUBJECTS, inputs):

            answers = parse_answers(
                value,
                subject["min"],
                subject["max"]
            )

            subject_answers.append(answers)

        # 점수 미리 계산
        scores = calculate_all_scores(subject_answers)

        st.write("### 저장할 점수")

        st.write(
            f"**{'/'.join(map(str, scores))}**"
        )

        # Notion 전송
        with st.spinner(
            "Notion에 오답노트를 생성하고 있습니다..."
        ):

            result = save_to_notion(
                round_name,
                subject_answers
            )

        st.success(
            "오답노트가 정상적으로 생성되었습니다."
        )

        st.write("### 저장 결과")

        for subject, score in zip(SUBJECTS, scores):

            st.write(
                f"{subject['name']}: {score}점"
            )

        st.write(
            f"**점수: {result['score_text']}**"
        )

        st.link_button(
            "Notion 오답노트 열기",
            result["url"],
            use_container_width=True
        )

    except Exception as e:

        st.error(str(e))
