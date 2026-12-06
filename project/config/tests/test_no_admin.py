def test_the_django_admin_site_is_gone(staff_client):
    response = staff_client.get("/valdymas/")

    assert response.status_code == 404
