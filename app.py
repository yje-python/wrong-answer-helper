
import os
import re
from datetime import datetime
from zoneinfo import ZoneInfo

import requests
import streamlit as st
from dotenv import load_dotenv
import streamlit.components.v1 as components

# ==========================================
# 1. 기본 설정
# ==========================================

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
RESULT_PROPERTY = "합/불합"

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

# 커스텀 오답 입력 컴포넌트
range_input_component = components.declare_component(
    "range_input",
    path=os.path.join(
        os.path.dirname(os.path.abspath(__file__)),
        "range_input"
    )
)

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

# @st.cache_resource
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

# @st.cache_resource
def get_database_schema():

    data_source_id = get_data_source_id()

    result = notion_request(
        "GET",
        f"/data_sources/{data_source_id}"
    )

    return result["properties"]


def validate_schema():

    schema = get_database_schema()

    print("===== NOTION SCHEMA =====")
    print(list(schema.keys()))

    if RESULT_PROPERTY not in schema:
        raise Exception(
            f"'{RESULT_PROPERTY}' 속성을 찾을 수 없습니다. "
            f"현재 조회된 속성: {list(schema.keys())}"
        )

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
    # 합격 여부 선택 옵션 확인
    if RESULT_PROPERTY not in schema:
        raise Exception(f"Notion DB에 '{RESULT_PROPERTY}' 속성이 없습니다.")
    
    if schema[RESULT_PROPERTY]["type"] != "select":
        raise Exception(f"'{RESULT_PROPERTY}' 속성은 Select 유형이어야 합니다.")
    
    options = schema[RESULT_PROPERTY]["select"]["options"]
    option_names = {option["name"] for option in options}
    
    for option_name in ["합격", "불합격"]:
        if option_name not in option_names:
            raise Exception(
                f"'{RESULT_PROPERTY}' 속성에 '{option_name}' 선택지가 없습니다."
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


def calculate_result(scores):
    average_score = sum(scores) / len(scores)

    passed = (
        all(score >= 40 for score in scores)
        and average_score >= 60
    )

    return "합격" if passed else "불합격"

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

    # 과목별 점수 및 합격 여부 계산
    scores = calculate_all_scores(subject_answers)
    score_text = "/".join(str(score) for score in scores)

    average_score = sum(scores) / len(scores)
    result_status = calculate_result(scores)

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

    # 합격 여부 저장
    properties[RESULT_PROPERTY] = {
        "select": {
            "name": result_status
        }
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
        "average_score": average_score,
        "result_status": result_status,
        "page_id": page_id
    }



# ==========================================
# 10. Streamlit 대시보드
# ==========================================
if "reset_inputs" not in st.session_state:
    st.session_state.reset_inputs = False

if "input_version" not in st.session_state:
    st.session_state.input_version = 0

if "last_result" not in st.session_state:
    st.session_state.last_result = None

if st.session_state.reset_inputs:
    st.session_state["회차"] = ""

    # 커스텀 입력 컴포넌트 초기화
    st.session_state.input_version += 1

    st.session_state.reset_inputs = False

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

# 저장 버튼 디자인
st.markdown(
    """
    <style>
    div.stButton > button {
        background-color: #000000;
        color: #FFFFFF;
        font-size: 18px;
        font-weight: 700;
        border: 1px solid #000000;
        border-radius: 8px;
    }

    div.stButton > button:hover {
        background-color: #333333;
        color: #FFFFFF;
        border-color: #333333;
    }

    div.stButton > button:disabled {
        background-color: #777777;
        color: #FFFFFF;
        border-color: #777777;
    }
    </style>
    """,
    unsafe_allow_html=True
)

st.caption(
    "회차와 과목별 오답 번호를 입력하면 "
    "Notion에 자동으로 저장됩니다."
)

st.divider()

round_name = st.text_input(
    "회차",
    placeholder="회차를 입력하세요",
    key="회차"
)

inputs = []
subject_answers = []
input_errors = []

for subject in SUBJECTS:

    st.subheader(subject["name"])

    value = range_input_component(
        minimum=subject["min"],
        maximum=subject["max"],
        value="",
        key=f"{subject['name']}_{st.session_state.input_version}",
        default=""
    )

    if value is None:
        value = ""

    try:
        answers = parse_answers(
            value,
            subject["min"],
            subject["max"]
        )

        subject_answers.append(answers)
        input_errors.append(None)

    except ValueError as e:

        subject_answers.append([])
        input_errors.append(str(e))

        st.error(str(e))

can_save = (
    bool(round_name.strip())
    and all(error is None for error in input_errors)
    and bool(NOTION_TOKEN)
    and bool(DATABASE_ID)
)

submitted = st.button(
    "Notion에 저장",
    type="primary",
    use_container_width=True,
    disabled=not can_save
)


# ==========================================
# 11. 저장 실행
# ==========================================

if submitted:
    try:
        result = save_to_notion(
            round_name,
            subject_answers
        )

        # 저장 결과 유지
        st.session_state.last_result = {
            "round_name": round_name,
            "scores": result["scores"],
            "average_score": result["average_score"],
            "result_status": result["result_status"],
            "url": result["url"]
        }

        # 입력값 초기화 예약
        st.session_state.reset_inputs = True

        st.rerun()

    except Exception as e:
        st.error(f"오류 유형: {type(e).__name__}")
        st.error(f"오류 내용: {str(e)}")


# 저장 결과 표시
if st.session_state.last_result is not None:

    last = st.session_state.last_result

    st.success("Notion에 오답노트를 저장했습니다.")

    st.write(f"회차: {last['round_name']}")
    st.write(f"1과목: {last['scores'][0]}점")
    st.write(f"2과목: {last['scores'][1]}점")
    st.write(f"3과목: {last['scores'][2]}점")
    st.write(f"평균: {last['average_score']:.1f}점")
    st.write(f"합격 여부: {last['result_status']}")

    st.link_button(
        "Notion 오답노트 열기",
        last["url"],
        use_container_width=True
    )


