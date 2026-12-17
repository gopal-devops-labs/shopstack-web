"""Web pages and user journeys, against the contract-checked fake API (see conftest.py)."""


def test_home_page_lists_products(web):
    response = web.get("/")
    assert response.status_code == 200
    assert "Mechanical Keyboard" in response.text
    assert "$89.99" in response.text
    assert "Out of stock" in response.text  # the webcam


def test_search(web):
    response = web.get("/", params={"q": "lamp"})
    assert "LED Desk Lamp" in response.text
    assert "Mechanical Keyboard" not in response.text
    assert "No products found" in web.get("/", params={"q": "zzz"}).text


def test_product_page(web):
    response = web.get("/products/2")
    assert response.status_code == 200
    assert "27-inch Monitor" in response.text
    assert 'action="/orders"' in response.text


def test_unknown_product_is_404_page(web):
    response = web.get("/products/999")
    assert response.status_code == 404
    assert "Product not found" in response.text


def test_place_order_and_view_confirmation(web):
    response = web.post("/orders", data={"product_id": "1", "quantity": "2", "email": "pat@example.com"})
    assert response.status_code == 303
    location = response.headers["location"]
    assert location.startswith("/orders/")

    confirmation = web.get(location)
    assert confirmation.status_code == 200
    assert "Mechanical Keyboard" in confirmation.text
    assert "$179.98" in confirmation.text
    assert "PLACED" in confirmation.text
    assert "23 in stock" in web.get("/products/1").text


def test_not_enough_stock_shows_message_on_product_page(web):
    response = web.post("/orders", data={"product_id": "6", "quantity": "5", "email": "pat@example.com"})
    assert response.status_code == 409
    assert "Only 3 left in stock" in response.text
    assert 'value="pat@example.com"' in response.text  # the form keeps what the user typed


def test_invalid_email_shows_message(web):
    response = web.post("/orders", data={"product_id": "1", "quantity": "1", "email": "nope"})
    assert response.status_code == 422
    assert "valid email" in response.text


def test_invalid_form_input_shows_error_page(web):
    response = web.post("/orders", data={"product_id": "1", "quantity": "99", "email": "a@b.co"})
    assert response.status_code == 422
    assert "Invalid input" in response.text


def test_order_history(web):
    web.post("/orders", data={"product_id": "1", "quantity": "1", "email": "sam@example.com"})
    web.post("/orders", data={"product_id": "2", "quantity": "1", "email": "sam@example.com"})
    response = web.get("/orders", params={"email": "sam@example.com"})
    assert response.status_code == 200
    assert response.text.count('href="/orders/') == 2
    assert "No orders found" in web.get("/orders", params={"email": "nobody@example.com"}).text
    assert web.get("/orders").status_code == 200  # empty lookup form


def test_unknown_order_and_page(web):
    assert web.get("/orders/999").status_code == 404
    assert "Page not found" in web.get("/does-not-exist").text


def test_footer_shows_both_tier_versions(web):
    text = web.get("/").text
    assert "web 9.9.9" in text
    assert "api 1.0.0-fake" in text  # from the API's X-App-Version header


def test_build_info_can_be_hidden(make_web):
    text = make_web(show_build_info=False).get("/").text
    assert "web 9.9.9" not in text


def test_footer_credits_the_author(make_web):
    """Every page credits the author and links to the lab's GitHub organization."""
    for show_build_info in (True, False):
        html = make_web(show_build_info=show_build_info).get("/").text
        assert "a lab project by" in html
        assert 'href="https://github.com/gopal-devops-labs"' in html


def test_promo_banner_feature_flag(make_web):
    assert "Free shipping" not in make_web().get("/").text
    assert "Free shipping" in make_web(feature_promo_banner=True).get("/").text
    custom = make_web(feature_promo_banner=True, promo_banner_text="Canary build!")
    assert "Canary build!" in custom.get("/").text


def test_static_css_and_security_headers(web):
    assert web.get("/static/styles.css").status_code == 200
    headers = web.get("/").headers
    assert "default-src 'self'" in headers["Content-Security-Policy"]
    assert headers["X-Frame-Options"] == "DENY"
    assert headers["X-Request-ID"]


def test_html_is_escaped(web):
    response = web.get("/", params={"q": "<script>alert(1)</script>"})
    assert "<script>alert(1)</script>" not in response.text
    assert "&lt;script&gt;" in response.text
