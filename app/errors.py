"""Hata yanıtları: sayfada Türkçe ve siteye uygun ekran, API'de JSON."""
from flask import current_app, jsonify, make_response, render_template, request
from werkzeug.exceptions import HTTPException

# kod: (başlık, açıklama)
_PAGES = {
    400: ("İstek anlaşılamadı", "Sayfayı yenileyip yeniden deneyin."),
    403: ("Bu sayfaya giriş izniniz yok", "Bu sayfa yalnızca yetkili hesaplara açıktır."),
    404: ("Sayfa bulunamadı", "Adres yanlış yazılmış veya sayfa kaldırılmış olabilir."),
    405: ("Bu sayfa böyle açılamaz", "Sayfaya ana sayfadaki bağlantılardan ulaşın."),
    429: ("Çok fazla istek gönderdiniz", "Biraz bekleyip yeniden deneyin."),
    500: ("Bir sorun oluştu", "Sorun bizden kaynaklanıyor. Biraz sonra yeniden deneyin."),
}
_FALLBACK = ("İşlem tamamlanamadı", "Biraz sonra yeniden deneyin.")


def wants_json_response():
    return (
        request.path.startswith("/api/")
        or request.is_json
        or request.accept_mimetypes.best == "application/json"
    )


def error_response(status, message=None, title=None):
    """Hatayı isteğin geldiği yere uygun biçimde döndürür; `message` verilmezse koda ait hazır metin kullanılır."""
    default_title, default_message = _PAGES.get(status, _PAGES[500] if status >= 500 else _FALLBACK)
    title, message = title or default_title, message or default_message
    if wants_json_response():
        return make_response(jsonify({"error": f"{title}. {message}" if message == default_message else message}), status)
    try:
        response = make_response(render_template("error.html", title=title, message=message), status)
    except Exception:
        # Hata sayfası da açılamıyorsa (ör. şablon bozuk) kişi yine de anlaşılır bir yazı görsün
        current_app.logger.exception("Hata sayfası oluşturulamadı.")
        response = make_response(f"{title}. {message}", status, {"Content-Type": "text/plain; charset=utf-8"})
    response.headers["Cache-Control"] = "no-store"
    return response


def init_errors(app):
    @app.errorhandler(HTTPException)
    def handle_http_error(error):
        if error.code is None or error.code < 400:
            return error  # Yönlendirme
        response = error_response(error.code)
        for name, value in error.get_headers():
            # 405'te Allow, 429'da Retry-After gibi başlıklar korunur
            if name.lower() not in ("content-type", "content-length"):
                response.headers[name] = value
        return response
