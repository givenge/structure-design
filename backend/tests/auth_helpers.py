def login(client, username="admin", password="CorrectHorseBatteryStaple42!"):
    status = client.get("/api/v1/auth/status").json()
    path = "/api/v1/auth/setup" if status["setup_required"] else "/api/v1/auth/login"
    response = client.post(path, json={"username": username, "password": password})
    assert response.status_code == 200, response.text
    client.headers["X-Session-Token"] = response.json()["token"]
    return response.json()["user"]
