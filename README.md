# 성장률 나침반

월간 경제지표로 한국의 분기·연간 성장률을 추정해 GitHub Pages에 올리는 저장소입니다. 비공식 추정이며 한국은행이나 정부의 공식 전망이 아닙니다.

## 처음 설정하기

1. GitHub에서 **공개(Public)** 저장소를 만듭니다.
2. 이 폴더의 파일을 올립니다: 저장소 화면 → Add file → Upload files.
3. `.github` 폴더는 숨김 폴더라 끌어다 놓을 때 빠지기 쉽습니다. 업로드 뒤 저장소에 보이지 않으면 Add file → **Create new file**을 누르고, 파일 이름 칸에 `.github/workflows/update.yml`을 입력한 뒤 함께 받은 `update.yml` 내용을 붙여 넣습니다.
4. [ECOS](https://ecos.bok.or.kr/api/)에서 인증키를 받아 Settings → Secrets and variables → Actions → New repository secret에 등록합니다. 이름은 `ECOS_API_KEY`입니다.
5. Settings → Pages → Source를 **GitHub Actions**로 바꿉니다.
6. Actions 탭 → 성장률 갱신 → **Run workflow**를 누릅니다. 끝나면 `https://아이디.github.io/저장소이름/`에서 볼 수 있습니다.

이후 평일 09:23, 17:23(한국시간)에 자동 실행됩니다. GitHub 사정으로 늦어질 수 있습니다.

## 화면 읽는 법

- **빗금과 점선**은 추정, 진한 색과 실선은 발표치입니다.
- **만약에**: 가정 하나만 바꿨을 때의 단순 계산입니다. 전망으로 인용하지 마세요.
- **자료 지연**: 통상 발표 시기가 지났는데 들어오지 않은 자료가 있으면 맨 위에 나타납니다. 기준 날짜는 `config.py`의 `DUE_DAYS`에서 고칩니다.
- **N일째 갱신되지 않았습니다**: 자동 실행이 5일 이상 멈췄다는 뜻입니다. Actions 탭을 확인하세요.

## 관세청 수출 속보

매월 1일(지난달 전체), 11일(1~10일), 21일(1~20일)께 나오는 관세청 보도자료를 자동으로 읽어 `data/flash.json`에 저장합니다. 자동 수집이 실패하면 Actions 기록에 노란 경고가 나오고, 속보 없이 계산합니다. 이때는 저장소의 `flash_manual.csv`에 한 줄을 직접 적으면 됩니다.

    month,days,daily
    2026-12,20,95.4

`days`는 10, 20, 31(월간) 중 하나, `daily`는 보도자료의 **일평균수출액 증가율(%)**입니다. 감소면 앞에 `-`를 붙입니다.

## 고치고 싶을 때

| 바꿀 것 | 파일 |
|---|---|
| 사이트 이름, 만든 이 | `config.py` |
| 색, 글자, 배치 | `template.html` |
| 속보 반영 비중 | `config.py`의 `FLASH_WEIGHT` |
| 갱신 시각 | `.github/workflows/update.yml` (UTC 기준) |
| 추정 방식 | `model.py` |
| 보조 화면(반도체, 분배, 경상수지 등) | `extras.py` |

## 실행이 실패하면

Actions 탭에서 빨간 표시를 누르면 원인이 나옵니다. 실패해도 이전 페이지는 그대로 남습니다.

- `INFO-100`: 인증키가 틀렸습니다. Secret을 다시 등록하세요.
- `ECOS_API_KEY가 없습니다`: Secret 이름을 확인하세요.
- `접속 실패`: ECOS가 일시적으로 응답하지 않는 경우입니다. 잠시 뒤 다시 실행하세요.
- 배포 단계 오류: Pages의 Source가 GitHub Actions인지 확인하세요.

## 내 컴퓨터에서 화면만 보기

    pip install -r requirements.txt
    python build.py --demo

`demo/index.html`이 생깁니다. 숫자는 가상 자료입니다.

## 기록

`data/history.csv`에 날짜별 추정치가 쌓입니다. 지우면 추정 변화 그래프와 발표치 비교가 처음부터 다시 시작됩니다.
