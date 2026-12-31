plugins { id("com.android.application") }

// 서버 주소는 공개 저장소에 적지 않는다. 빌드할 때만 넣고, 비워 두면 앱이 처음 켤 때 묻는다.
val serverUrl = providers.environmentVariable("COIN_SERVER_URL").orElse("").get().trim().trimEnd('/')
require(serverUrl.isEmpty() || Regex("https://[A-Za-z0-9.-]+(:\\d+)?").matches(serverUrl)) { "COIN_SERVER_URL 은 https:// 로 시작하는 주소만" }
// 서명 열쇠도 저장소에 두지 않는다
val keyFile = providers.environmentVariable("COIN_KEYSTORE").orNull

android {
    namespace = "io.github.coinmonitor"
    compileSdk = 36
    defaultConfig {
        applicationId = "io.github.coinmonitor"
        minSdk = 26
        targetSdk = 36
        versionCode = 2
        versionName = "1.0.1"
        buildConfigField("String", "SERVER_URL", "\"$serverUrl\"")
    }
    buildFeatures { buildConfig = true }
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    if (keyFile != null) signingConfigs.create("own") {
        storeFile = file(keyFile)
        storePassword = System.getenv("COIN_KEYSTORE_PASSWORD")
        keyAlias = "coin"
        keyPassword = storePassword
    }
    buildTypes.getByName("release") {
        isMinifyEnabled = true
        if (keyFile != null) signingConfig = signingConfigs.getByName("own")
    }
}
