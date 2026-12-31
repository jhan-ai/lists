# SIGNAL · 통신 연구 일정

[홈페이지](https://jhan-ai.github.io/lists/) · [수집·배포 실행 기록](https://github.com/jhan-ai/lists/actions)

국제 통신·네트워크 학회, WLAN 특집호와 [통신·디지털 트윈 분야의 JCR Q1 특집호](https://jhan-ai.github.io/lists/#q1)를 한곳에서 확인하는 웹사이트입니다. GitHub Pages와 GitHub Actions로 운영하며 별도 서버나 유료 API 키가 필요하지 않습니다.

## 제공 기능

- **국제 학회**: 학회명, 개최 장소, 개최 기간, 남아 있는 논문 제출 마감, 공식 출처. 일반 논문·초록·포스터/데모·Recent Results 등의 제출 기회가 남은 학회만 표시합니다. 워크숍·특별세션 마감과 지난 제출일, 최종 원고·제안서 제출일은 목록·정렬·건수에서 제외합니다. 표시할 제출일이 아직 확인되지 않은 학회도 목록에 나오지 않지만 확인 대상으로 등록된 학회는 계속 점검합니다.
- **WLAN Special Issues**: CFP 모집 범위에 IEEE 802.11, WLAN, wireless LAN, Wi-Fi가 명시된 특집·컬렉션. 신규 논문 제출 마감이 지나면 숨깁니다.
- **Q1 특집호** 탭에서 [통신](https://jhan-ai.github.io/lists/#q1/communications) 또는 [디지털 트윈](https://jhan-ai.github.io/lists/#q1/digital-twin)을 다루는 특집호·특별 섹션·저널 컬렉션을 찾을 수 있습니다. [두 분야 모두](https://jhan-ai.github.io/lists/#q1/both)를 선택하면 한 공고에서 두 분야를 함께 모집하는 경우만 표시합니다. 기존 WLAN 탭은 저널 등급 제한 없이 유지합니다. 두 탭에 함께 표시되는 공고는 ‘30일 이내’에서 한 번만 셉니다.
- 검색, 가장 가까운 제출 마감순 정렬, 모바일 화면, 수집 상태와 확인 시각. 여러 제출 트랙이 있으면 남아 있는 마감 중 가장 가까운 날짜로 정렬합니다.
- 매일 **09:17 한국시간**에 공식 출처를 수집하고 `data/catalog.json`을 갱신한 뒤 재배포합니다. GitHub 예약 작업은 지연될 수 있습니다.
- 방문 중인 페이지는 마감 시점에 목록을 다시 계산하며, 새로고침이나 다음 날의 수집을 기다리지 않고 지난 제출 항목을 숨깁니다. 페이지에 돌아왔을 때도 다시 확인합니다.
- 날짜만 공지되고 시간대가 없는 경우 **홈페이지 표시 기준으로 한국시간 해당 날짜 종료**를 적용합니다. 공식 공지에 AoE(UTC−12)가 명시되어 있으면 AoE 기준을 유지하며, 정확한 시각과 UTC 오프셋이 있는 경우 해당 시각을 사용합니다. 이는 표시 정책이며 공식 제출 시각을 새로 추정해 공지하는 것이 아닙니다.
- 열린 페이지는 서버에 저장된 최신 데이터를 **30분마다 다시 읽습니다**. 탭으로 돌아왔을 때 마지막 읽기가 15분 이상 전이면 다시 읽습니다. 원문 사이트를 재수집하는 하루 1회 작업과는 별개입니다.

## Q1 판단과 공고 범위

[Clarivate 2026년판 JCR](https://journalcitationreports.zendesk.com/hc/en-gb/articles/47808238546705-2026)의 2025년 Journal Impact Factor(JIF)를 사용하며, [수정 공지](https://journalcitationreports.zendesk.com/hc/en-gb/articles/47808147130129-2026)가 있는 저널은 정정값을 우선합니다. 한 분야 이상에서 JIF 기준 Q1이 확인되어야 합니다. 저널이 여러 분야에 속하면 카드에 Q1을 확인한 분야를 명시합니다. SJR, CiteScore, JCI의 분위나 임의의 IF 절단값을 대신 쓰지 않습니다.

[저널별 확인 근거](config/jcr-journals.json)는 공개된 Clarivate 정정 자료, 학회·출판사 자료, 대학도서관과 분야별 JCR 공개 조회 자료를 대조해 작성했습니다. Q1 탭에서 지표와 분야의 근거를 확인할 수 있습니다. 연간 JCR 판이 바뀌면 근거와 수치를 다시 대조한 후 이 파일의 연도와 저널 목록을 함께 교체합니다. 매일 갱신하는 대상은 공고와 마감이며, JCR 연간 순위는 확인한 판으로 고정합니다.

Q1 탭의 ‘Q1 확인 기준과 조사 범위’에 현재 조사 저널을 공개합니다. [수집 설정](config/sources.json)에 등록한 공식 모집 페이지에서 새 공고를 찾고, [개별 확인 공고](data/q1-seed.json)는 각 공식 원문을 다시 점검합니다. 일부 저널은 공식 개별 공고만 추적합니다. ScienceDirect처럼 자동 접근이 제한된 경우 마지막 공개 확인일과 기존 마감을 보존하며 ‘이전 확인 자료’로 구분합니다. 등록 범위 밖의 저널이나 자동 접근이 불가능한 페이지의 새 공고는 누락될 수 있습니다.

IEEE 학회 표·PDF, KeAi의 디지털 통신 저널, Nature의 공개 모집 목록 등을 확인합니다. 범위가 넓은 Nature Communications와 Scientific Reports는 제목·요약으로 후보를 선별하고 상세 본문을 확인합니다. 통신은 공학적 네트워크·통신 기술과 관련 정책을 포함합니다. 저널명이나 저자 소개에만 나타나는 키워드와 생물학의 세포 간 신호 전달은 통신 분야로 집계하지 않습니다. 원문에서 관련성이 확인된 일부 공고는 한국어 요약을 함께 표시합니다.

초기 논문 제출일이 확인된 공고만 대상으로 삼으며, 수정본·최종본 제출일과 특집 제안서 마감은 제외합니다. 모집 대상이 특정 학회의 확장 논문 등으로 제한된 경우 공고에 제약을 표시합니다. 목록과 본문에 서로 다른 최초 마감이 있고 연장 여부가 불분명하면 두 날짜를 안내하고 이른 날짜를 기준으로 정렬·만료 처리합니다.

## 자동 수집의 범위와 정확성

`config/`에 등록된 공식 학회 일정과 출판사의 CFP 목록에서 새 항목을 찾습니다. 홈페이지 메뉴, Authors/Important Dates 허브, 연결된 CFP와 공개 PDF까지 범위를 정해 탐색하며, 동적으로 본문을 불러오는 CoNEXT는 공식 페이지가 연결한 공개 데이터와 본문 파일을 읽습니다. 제출 라운드와 논문 종류를 구분하며, 표시되는 각 날짜에 근거 페이지 링크를 붙입니다. 초기 확인 자료는 `data/seed.json`, 근거와 제외 사유는 `data/research-notes.json`에 있습니다. 통신 분야 전체를 빠짐없이 검색하는 서비스는 아닙니다. 새 출판사·학회는 수집 소스에 추가할 수 있습니다.

2026-12-06 사용자 지정 범위에서 **MDPI, IEEE OJ-COMS**와 **ICBC, HPSR, LatinIoT, NetSoft, MeditCom, CTW, HEALTHCOM, SmartGridComm, USENIX OSDI, USENIX Security**는 제외합니다. `config/sources.json`의 `exclusions`를 수집 전에 적용해 기존 자료와 공식 디렉터리에서 다시 들어오지 않도록 하며, 같은 정책을 공개 데이터에도 포함해 화면에서 재확인합니다. 특정 저널은 저널명과 공식 URL 경로로 구분하여 다른 IEEE 저널에 영향을 주지 않습니다. 과거 감사 파일은 당시 확인 근거로 보존되며 현재 수집 대상 목록과는 다릅니다.

필수 확인 대상 학회는 **ACM MobiCom·MobiHoc·CoNEXT, IEEE WCNC·CCNC·APWCS·ICUFN, USENIX NSDI, ICOIN**입니다. [지정 학회 공식 출처 점검](data/source-audit-required-2026-12-06.json)에 확인 근거를 기록했습니다. 다음 회차가 아직 공지되지 않았거나 제출이 끝난 경우에도 공식 출처를 계속 확인하되, 미공개 개최일과 마감일을 추정해 표시하지 않습니다. 종료된 USENIX ATC는 추가하지 않습니다.

지정 저널은 **IEEE JSAC, TVT, TNET, Transactions on Consumer Electronics(TCE), TNSE, Communications Magazine, ICT Express, Journal of Communications and Networks(JCN), IEEE Transactions on Mobile Computing(TMC), IEEE Access, IEEE Transactions on Aerospace and Electronic Systems(TAES), IEEE Internet of Things Journal, IEEE Transactions on Wireless Communications(TWC), IEEE Transactions on Communications(TCOM)**입니다. 특집호의 모집 주제에 WLAN·IEEE 802.11·Wi-Fi가 명시되어 있고 신규 논문 마감이 남아 있을 때만 공고 목록에 표시합니다. 조건에 맞는 공고가 없어도 저널은 확인 대상으로 유지합니다. [지정 저널 공식 출처 점검](data/source-audit-journals-2026-12-06.json), [ComMag·TMC·TWC·TCOM 점검](data/source-audit-expansion-a-2026-12-06.json), [Access·IoT Journal·TAES 점검](data/source-audit-expansion-b-2026-12-06.json), [ICT Express·JCN·ICOIN 점검](data/source-audit-expansion-c-2026-12-06.json)에 근거를 기록했습니다.

ICT Express는 KICS의 공식 논문 모집 게시판을 확인하며, JCN은 공식 Special Issues 페이지에 직접 실린 공고를 읽습니다. IoT Journal·TAES는 현재 모집 목록에서 연결한 공식 CFP를 확인합니다. 특집 목록을 확인할 수 없는 저널은 공식 저널 홈페이지의 실제 공고 링크를 점검하고 그 확인 범위를 기록합니다. 일반 상시 투고 안내, 특집호 제안서 모집, 날짜 없는 계속 모집 안내를 임의의 미래 마감으로 바꾸지 않습니다.

출판사 페이지가 접근을 차단하거나 구조를 바꾸면 자동 확인이 실패할 수 있습니다. 이때 기존 확인 자료를 보존하고 접힌 상세 영역에서 실제로 방문한 URL과 결과를 공개합니다. 수집 상태는 **완료**, **일부 확인**, **자동 접근 제한**, **차기 공지 미확인**, **오류**로 구분합니다. 정상인 현재 학회와 별개로 아직 없는 차년도 주소를 추가 탐색한 결과는 현재 학회의 실패로 합산하지 않습니다. 일반 브라우저나 검색 서비스에서 내용을 볼 수 있다는 사실을 자동 수집 성공으로 취급하지 않습니다. 확인 실패는 사용자에게 작업을 요청하거나 논문 접수가 마감되었다는 의미가 아닙니다.

2026-12-06 [자동 접근 제한 조사](data/access-audit-2026-12-06.json)에서는 GLOBECOM의 차단된 과거 뉴스와 별개로 공식 Authors/CFP 페이지를 정상 확인했습니다. Elsevier Computer Networks·Computer Communications는 HTTP 요청과 일반 Chromium에서 모두 차단됐으며, 과거 저널 주소도 같은 ScienceDirect 주소로 연결됩니다. [Elsevier 공식 지원 안내](https://www.elsevier.support/sciencedirect/answer/why-am-i-getting-an-error-message-indicating-that-my-ip-address-has-been-blocked)는 프로그램을 통한 웹사이트 접근 대신 API를 안내합니다. 다만 공개 문서에서 CFP 마감 제공 API를 확인하지 못했으므로 API 키만으로 해결된다고 가정하지 않습니다. RSS는 발행된 논문 알림이라 CFP 마감의 대체 자료로 사용하지 않습니다. 공식 대체 공지·PDF를 확보하거나 출판사가 CFP 데이터 접근을 승인하는 경우 연동할 수 있으며, 그전에는 차단 상태와 이전 확인 자료를 그대로 보존합니다.

공식 링크를 직접 따라 확인한 점검 기록은 [학회 출처 점검](data/source-audit-conferences.json)과 [저널 출처 점검](data/source-audit-journals.json)에 있습니다. 수동 점검에서 확인한 자료와 정기 수집 실행 결과를 구분해 기록합니다. 마감 연장, 복수 제출 라운드, 아직 발표되지 않은 일정은 원문 확인이 필요합니다. 특집 제목이 WLAN 전용이 아니더라도 **모집 주제에 WLAN이 명시된 특집**을 포함하며, 단순히 편집자 소개에 Wi-Fi가 등장하는 경우는 포함하지 않습니다. 최종 원고·수정 원고 마감을 신규 논문 제출 마감으로 사용하지 않습니다.

## GitHub Pages 배포

저장소는 `jhan-ai/lists`, 기본 브랜치는 `main`입니다.

1. 저장소 **Settings → Pages → Build and deployment → Source**에서 **GitHub Actions**를 선택합니다.
2. `.github/workflows/update-and-deploy.yml`이 포함된 소스를 `main`에 올립니다.
3. **Actions → Refresh research lists and deploy Pages**에서 실행 결과를 확인합니다. 수동 실행은 **Run workflow**를 사용합니다.
4. 배포 성공 후 `https://jhan-ai.github.io/lists/`에서 확인합니다.

워크플로는 `contents: write`로 갱신 데이터를 저장하고, 배포 단계는 `pages: write` 및 `id-token: write`를 사용합니다. 테스트·수집·정적 빌드 후 동일 실행 안에서 Pages에 배포합니다. 데이터 저장 커밋으로 다음 예약 작업이 사용할 이전 수집 결과를 보존합니다. 저장소 규칙이 봇의 `main` 쓰기를 막는 경우 워크플로 실행 기록에 오류가 표시됩니다.

## 로컬 실행

Python 3.12 이상, Node.js 20 이상을 사용합니다.

```sh
python -m pip install -r requirements.txt
python -m unittest discover -s tests -p 'test_*.py'
node --test tests/*.test.mjs
python scripts/update_data.py
node tooling/build.mjs
node tooling/preview.mjs
```

브라우저에서 `http://127.0.0.1:4173/lists/`를 엽니다. `dist/`에는 홈페이지와 필요한 정적 파일만 들어갑니다. 소스, 테스트, 수집 설정, 로컬 패키지는 배포 산출물에서 제외됩니다.

## 유지보수

- 새로운 소스: `config/`의 수집 목록을 변경합니다. 각 사이트 구조에 맞는 파서가 필요한 경우 `scripts/update_data.py`와 테스트를 함께 수정합니다.
- 공식 확인 자료 보완: `data/seed.json`에 실제 공식 출처와 날짜를 기록합니다. 임의로 연간 날짜를 복사하지 않습니다.
- 수집 오류: 홈페이지의 출처 상태와 Actions 로그를 확인합니다. 개별 출처 오류 때문에 기존 목록 전체를 지우지 않습니다.
- 예약 실행: GitHub 운영 정책에 따라 예약이 지연되거나 비활성화될 수 있습니다. `data/catalog.json`의 갱신 시각과 Actions 탭에서 정상 작동을 확인할 수 있습니다.

공식 배포 문서: [GitHub Pages 사용자 정의 워크플로](https://docs.github.com/en/pages/getting-started-with-github-pages/using-custom-workflows-with-github-pages), [GitHub Actions 예약 실행](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#schedule).
