
import os
import requests
from dotenv import load_dotenv

load_dotenv(override=True)

token = os.getenv("NOTION_TOKEN", "").strip()

if not token:
    print("토큰을 불러오지 못했습니다.")
    exit()

headers = {
    "Authorization": f"Bearer {token}",
    "Notion-Version": "2025-09-03"
}

response = requests.get(
    "https://api.notion.com/v1/users/me",
    headers=headers,
    timeout=30
)

print("상태 코드:", response.status_code)

if response.status_code == 200:
    print("인증 성공!")
    data = response.json()
    print("Integration 이름:", data.get("name"))

elif response.status_code == 401:
    print("인증 실패: 토큰을 다시 확인해 주세요.")
    print(response.json())

else:
    print(response.text)
