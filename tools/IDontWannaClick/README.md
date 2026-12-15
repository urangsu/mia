# IDontWannaClick 3.9.0 · 회사 반입 검토용

MIA 금속 시황 수집기와 독립된 Chromium 계열 확장 프로그램입니다. MIA 실행기, Python 환경, ChromeDriver, ERP, ECM, DRM 설정을 수정하지 않습니다.

## 배포 구성

| 경로 | 내용 | 등록 상태 |
| --- | --- | --- |
| [COMPANY_SETUP_GUIDE_KO.txt](COMPANY_SETUP_GUIDE_KO.txt) | 회사 반입·설치·보안 검토 안내 | 안내 문서 |
| extension/ | Manifest V3 확장 프로그램 소스 | 로컬 반입 패키지 준비, GitHub 소스 등록 필요 |
| SHA256SUMS.txt | 소스 파일별 SHA-256 | 로컬 패키지 포함 |
| bring_in/IDontWannaClick_3.9.0_company.zip | 회사 반입 검토용 표준 ZIP | 로컬 패키지 준비, GitHub ZIP 등록 필요 |

기존 개인용 3.9.0을 기준으로 개인 생년월일과 블로그 ID 하드코딩을 제거한 별도 배포본입니다. 전체 도우미 및 민감한 자동동작은 새 설치에서 기본 OFF이며, 본인 프로필은 직접 등록해야 합니다.

회사 정보보호 담당자의 반입·설치 승인 후 사용합니다. 개인 이벤트 및 설문 보조 기능이 포함되어 있으므로 업무용 사용 가능 여부를 별도로 검토합니다. 사내 보안 정책을 우회하지 않습니다.

Git에는 실제 개인 프로필 JSON, 인증정보, 실서비스 DOM 캡처, 회사 DB·Excel·업무 자료를 등록하지 않습니다.

## 검증 범위

반입 변형의 JavaScript 문법, Manifest 참조 파일, 개인정보 기본값 제거 및 팝업의 설정 저장·내보내기·가져오기 Chromium 모의 검사를 진행했습니다. 회사 실환경 설치와 실제 서비스 동작 및 기존 기능 전체 회귀 검사는 미검증입니다.
