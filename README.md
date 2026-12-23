# KSP Druk 3D

Wtyczka do Blendera, która wczytuje statki z **Kerbal Space Program 1** prosto z zapisów gry i robi z nich szczelne modele do druku 3D (STL). KSP nie musi być włączone.

*Blender add-on that loads Kerbal Space Program craft straight from your saves and turns them into watertight, printable STL files. The interface is in Polish.*

## Co robi

- **Lista statków** ze wszystkich zapisów, z wyszukiwarką.
- **Obsługa modów**: czyta `ModuleManager.ConfigCache`, więc widzi części tak, jak gra (TweakScale, warianty, B9PartSwitch, osłony silników).
- **Animacje z gry**: ładownie, podwozie, panele i anteny mają suwaki. Drukuje się poza, którą widać.
- **Jedna szczelna bryła**: wypełnia środek, zamyka szczeliny i pogrubia za cienkie detale.
- **Cięcie na kawałki**, gdy model nie mieści się na stole, z otworami 2 mm na kołki z filamentu 1,75 mm.
- **Ustawienia dla FDM i żywicy.**

## Instalacja

Potrzebny jest Blender 5.0 lub nowszy (sprawdzone na 5.3).

1. Pobierz [ksp_druk3d-1.2.1.zip](https://github.com/JamJamJemeu/ksp-druk3d/raw/main/pobierz/ksp_druk3d-1.2.1.zip). Nie rozpakowuj go.
2. W Blenderze: **Edit → Preferences → Get Extensions → strzałka w prawym górnym rogu → Install from Disk** i wskaż plik zip.
3. W widoku 3D wciśnij **N** i otwórz zakładkę **KSP**.

Folder KSP wykrywa się sam w typowych miejscach Steama. Jeśli nie, wskaż go w sekcji **Foldery**.

> KSP musi być przynajmniej raz uruchomione z ModuleManagerem, żeby istniał plik `GameData/ModuleManager.ConfigCache`.

## Użycie

1. Wybierz statek i kliknij **1. Wczytaj statek**.
2. Ustaw drukarkę, pole druku i rozmiar: „Zmieść na stole” albo skala 1:N.
3. Opcjonalnie: ustaw ruchome części suwakami albo zaznacz fragment i kliknij **Tylko zaznaczone**.
4. Kliknij **2. PRZYGOTUJ DO DRUKU**. Pliki trafią do `Dokumenty/KSP-druk3D`.

## Ograniczenia

- Nie wszystkie części proceduralne są obsługiwane, np. skrzydła B9 są pomijane.
- Części robotyczne (Breaking Ground) wczytują się w pozycji spoczynkowej.
- Tekstury nie są wczytywane.
- Plik STL nazywa się od statku i skali, więc drugi element tego samego statku w tej samej skali nadpisze pierwszy.
- Przed drukiem obejrzyj model w slicerze.

## Licencja

GPL-2.0-or-later, zobacz [LICENSE](LICENSE). Plik `ksp_druk3d/mu.py` (odczyt modeli `.mu`) pochodzi z [io_object_mu](https://github.com/taniwha/io_object_mu) autorstwa taniwha.

Repozytorium nie zawiera żadnych modeli ani plików z gry i modów. Projekt fanowski, niezwiązany z twórcami Kerbal Space Program. Modele z modów mają własne licencje, sprawdź je przed udostępnieniem wydruków lub plików STL.
