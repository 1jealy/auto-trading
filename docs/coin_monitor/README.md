# 코인 모니터

코인 시세를 실시간으로 보는 웹 앱이에요. 설치 없이 브라우저에서 바로 열려요.

**[바로 열기](https://1jealy.github.io/coin-monitor/)**

> **실제 돈은 쓰지 않아요.** 계좌는 예시이고, 주문하는 기능이 없어요. **투자 권유가 아니에요.**

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="img/preview-dark.png">
  <img src="img/preview-light.png" alt="비트코인 1분 캔들 그래프와 20개·60개 평균선, 거래량이 보이는 시세 화면">
</picture>

## 화면

| 화면 | 무엇을 보나 |
|---|---|
| [시세](https://1jealy.github.io/coin-monitor/index.html) | 여러 코인의 1분~1일 캔들 그래프, 20개·60개 평균선, 호가, 최근 체결, 지금 사서 바로 팔면 드는 비용 |
| [내 계좌](https://1jealy.github.io/coin-monitor/account.html) | 총 자산과 손익, 계좌 가치 그래프, 가격·손익 알림. **예시 계좌**에 실제 가격만 입힌 거예요 |
| [모의 투자](https://1jealy.github.io/coin-monitor/paper.html) | 규칙 하나(#8)를 2026년 11월 14일부터 가짜 돈으로 따라 하고, 비트코인을 그냥 들고 있는 것과 견줘요 |

**모의 투자 화면의 #8은 이미 탈락한 규칙이에요.** 처음 시험에서는 통과했지만, 처음 보는 기간으로 다시 시험하니 떨어졌어요. 어떻게 움직이는지 구경하는 용도로만 남겨 두었어요.

## 알아 둘 점

- **가격은 빗썸의 공개 시세예요.** 브라우저가 직접 받아 와요.
- **따로 두는 서버가 없어요.** 알림 조건 같은 설정은 보고 있는 기기에만 저장돼요.
- **앱처럼 쓰려면** 폰에서 홈 화면에 추가하세요. 안드로이드 크롬은 메뉴 → 홈 화면에 추가, 아이폰·아이패드 사파리는 공유 → 홈 화면에 추가예요.
- 밝은 화면과 어두운 화면은 오른쪽 위 단추로 바꿔요.

## 자동매매 연구와의 관계

이 앱은 [auto-trading](https://github.com/1jealy/auto-trading) 연구에서 화면만 떼어 낸 거예요. 지금 지켜보는 전략들의 성적, 과거 자료로 시험한 방법들의 결과, 배운 것은 그쪽 README에 있어요.

화면 파일과 이 README는 auto-trading 에서 만들어 올려요. 고칠 때는 그쪽을 고쳐야 해요.

## 사용한 공개 라이브러리

- [Lightweight Charts](https://github.com/tradingview/lightweight-charts) (Apache-2.0)
- [Pretendard](https://github.com/orioncactus/pretendard) (SIL OFL 1.1)
