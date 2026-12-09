# 학교 선생님용 클로드 스킬

claude.ai → 왼쪽 메뉴 **플러그인 → 추가 → 마켓플레이스 추가** 에 이 저장소 주소를 넣으면 아래 두 스킬을 바로 설치할 수 있습니다.

꾸러미 **pungsan-1210** 하나에 세 스킬이 들어 있습니다(「+」 한 번).

| 스킬 | 하는 일 | 부르기 |
|---|---|---|
| pungsan-setup | 풍산중 연수 연습 파일 묶음을 한 번에 내려받기 | `/pungsan-setup` 또는 「연수 연습 파일 줘」 |
| hwp-edit | 한글 문서(.hwp·.hwpx)를 서식 그대로 읽고 고치기 | `/hwp-edit` |
| ib-myp-assessment | IB MYP 방식 수행평가 초안 설계 | `/ib-myp-assessment` |

- 결과는 초안입니다. 보내기·제출은 선생님이 확인하고 직접 하세요.
- 학생 실명·성적 같은 개인정보는 넣지 마세요.
- hwp-edit 안의 한글 엔진은 오픈소스 [rhwp](https://github.com/edwardkim/rhwp)(MIT)입니다. 라이선스는 `plugins/pungsan-1210/skills/hwp-edit/licenses/`.
- 연습 묶음(`pungsan-setup/assets/풍산중_연습.zip`)은 모두 지어낸 가상 자료입니다.

Claude Code에서는 `/plugin marketplace add indiafish299/school-skills` 로도 추가할 수 있습니다.
