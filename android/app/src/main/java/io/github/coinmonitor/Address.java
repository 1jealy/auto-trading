package io.github.coinmonitor;

import java.net.URI;

/** 서버 주소 규칙. 안드로이드 기능을 쓰지 않아 따로 시험할 수 있다. */
final class Address {
    private Address() {}

    /** "https://주소[:포트]" 로 다듬는다. https 가 아니거나 주소가 아니면 null. */
    static String clean(String s) {
        try {
            URI u = new URI(s == null ? "" : s.trim());
            if (!"https".equalsIgnoreCase(u.getScheme()) || u.getHost() == null || u.getUserInfo() != null) return null;
            return "https://" + u.getHost().toLowerCase() + (u.getPort() > 0 && u.getPort() != 443 ? ":" + u.getPort() : "");
        } catch (Exception e) {
            return null;
        }
    }

    /** 앱 안에서 열어도 되는 주소인가(우리 서버만). 나머지는 휴대폰 브라우저로 연다. */
    static boolean inside(String server, String url) {
        return server != null && server.equals(clean(url));
    }
}
