from openpilot.selfdrive.carrot.server.features import cars


def test_only_hkg_can_be_selected(monkeypatch, tmp_path):
  (tmp_path / "SupportedCars").write_text("Kia Test 2030\n")
  (tmp_path / "SupportedCars_toyota").write_text("Toyota Test 2030\n")
  monkeypatch.setattr(cars, "SUPPORTED_CAR_GLOB", str(tmp_path / "SupportedCars*"))
  _, makers = cars.load_supported_cars()
  assert set(makers) == {"Hyundai", "Kia", "Genesis"}
  assert "Kia Test 2030" in makers["Kia"] and "Kia EV6 (with HDA II) 2022-24" in makers["Kia"]
