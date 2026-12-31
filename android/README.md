# 휴대폰 앱 (APK)

서버의 모의 투자 화면을 여는 작은 앱입니다. 계산·기록·주문 기능은 없고, 권한은 인터넷 하나만 씁니다.
화면은 서버에서 받으므로 화면을 고쳐도 앱을 다시 만들 필요가 없습니다.

## 만들기

안드로이드 SDK(platform 36, build-tools 36), Java 17 이상, Gradle 8.13 이상이 필요합니다.

```bash
export ANDROID_HOME=SDK폴더
export COIN_SERVER_URL=https://내서버주소        # 비워 두면 앱이 처음 켤 때 묻습니다
export COIN_KEYSTORE=/안전한곳/coin.jks COIN_KEYSTORE_PASSWORD=비밀번호
keytool -genkeypair -keystore $COIN_KEYSTORE -storepass:env COIN_KEYSTORE_PASSWORD -alias coin -keyalg RSA -keysize 3072 -validity 10000 -dname CN=coin-monitor   # 처음 한 번
gradle -p android assembleRelease               # android/app/build/outputs/apk/release/app-release.apk
```

- **주소, 서명 열쇠, APK는 이 공개 저장소에 올리지 않습니다.** APK 안에는 서버 주소가 들어 있습니다.
- 서명 열쇠가 다르면 덮어 설치되지 않습니다. 그때는 앱을 지우고 다시 설치한 뒤 접속 코드를 한 번 더 입력합니다.
