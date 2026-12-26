# Interactive Diff Auditor

Lokalny audytor kodu w Pythonie z interfejsem FastAPI i workflow GitHub Actions. Wykrywa potencjalne sekrety, instrukcje debugowania, TODO/FIXME i ogólne `except:`. Reguły są heurystyczne i mogą zgłaszać poprawny kod lub pomijać problemy.

## Wymagania i instalacja

Python 3.10+ oraz Git do trybów porównywania zmian. Uruchom terminal w katalogu projektu. Utworzenie środowiska i instalacja zależności są osobnymi, świadomymi krokami przygotowawczymi.

Linux i macOS

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
```

Windows PowerShell

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

Jeśli PowerShell blokuje aktywację, użyj bezpośrednio `.\.venv\Scripts\python.exe` zamiast `python`. Sam skan terminalowy nie wymaga instalacji FastAPI ani Uvicorn.

## Uruchomienie

Podaj jawnie pliki lub katalogi, które mają zostać sprawdzone. Ścieżki muszą znajdować się w bieżącym katalogu lub pod nim. `.` oznacza cały bieżący katalog.

```bash
python -B auditor.py scan src tests
python -B auditor.py scan src --json
python -B auditor.py serve src --open
python -B auditor.py serve . --port 8765
```

Interfejs działa pod adresem `http://127.0.0.1:8765`. Wybierz zgłoszenie, obejrzyj plik po obu stronach i sprawdź proponowaną linię. Czerwień oznacza oryginalną linię, a zieleń zmienioną propozycję. Pole edycji pozwala wpisać własną linię. Puste pole usuwa linię. **Zatwierdź i zapisz** zapisuje wyłącznie zaakceptowaną zmianę. **Odrzuć propozycję** ukrywa zgłoszenie do odświeżenia audytu, bez zapisu. `Ctrl+C` zatrzymuje serwer.

Dla `except:` program proponuje `except Exception:`. Dla prostego samodzielnego `print()` lub `console.log()` proponuje usunięcie linii. Obie zmiany mogą wpłynąć na działanie programu, zwłaszcza gdy argument ma skutki uboczne. Sekrety i TODO wymagają własnej propozycji lub odrzucenia. Ujawnione sekrety należy również unieważnić lub obrócić. Podgląd lokalny zawiera kod źródłowy, więc może zawierać sekrety.

### Audyt zmian Git

Uruchom polecenia z katalogu głównego repozytorium.

```bash
python -B auditor.py scan . --staged
python -B auditor.py serve src --base origin/main --open
```

`--staged` sprawdza dodane linie z indeksu Git. Jeśli zawartość pliku roboczego różni się od indeksu, zapis jest wyłączony. `--base` porównuje śledzone pliki robocze z punktem wspólnym wskazanej gałęzi i `HEAD`, uwzględniając zmiany robocze. Nieśledzone pliki nie są częścią porównania Git. Bez tych opcji audyt obejmuje wszystkie linie w podanym zakresie, także pliki nieśledzone.

## Zasady dostępu i zapisu

- Skanowanie otwiera pliki tylko do odczytu. Nie wykonuje analizowanego kodu. Pomija `.git`, `node_modules`, `.venv`, dowiązania, rozpoznane pliki binarne, pliki niebędące UTF-8 i pliki większe niż 1 MiB.
- Raport terminalowy nie zawiera treści wykrytych linii. Interfejs lokalny pokazuje treść plików w dozwolonym zakresie.
- Serwer nasłuchuje wyłącznie na `127.0.0.1`. Żądania zapisu wymagają losowego tokenu sesji. Przed zapisem program sprawdza sumę SHA-256 pliku i odmawia zapisu, jeśli plik się zmienił. Zatwierdzony zapis używa pliku tymczasowego i atomowej podmiany.
- Po zatwierdzeniu audyt jest odświeżany. Program nie wykonuje `git add`, commitów ani push. W trybach Git korzysta z lokalnej konfiguracji Git, więc używaj zaufanej konfiguracji repozytorium.

## GitHub Actions

Skopiuj repozytorium wraz z `.github/workflows/audit.yml` na GitHub. Workflow uruchamia testy na Linux, Windows i macOS oraz audyt na Linux przy pull requestach i ręcznie z zakładki **Actions**. W pull requeście sprawdza dodane linie względem gałęzi bazowej. Ręczne uruchomienie skanuje cały zakres. Uprawnienia workflow ograniczono do odczytu zawartości.

Kod wyjścia `0` oznacza brak zgłoszeń HIGH, `1` oznacza wykrycie HIGH, a `2` błąd uruchomienia. Zgłoszenia MEDIUM i LOW są informacyjne. Aby blokować scalanie, skonfiguruj wymagany status tego workflow w regułach ochrony gałęzi.

GitHub Actions wykonuje audyt bez interfejsu i bez zapisu zmian. Przegląd oraz zatwierdzanie odbywają się lokalnie w repozytorium. Po zatwierdzeniu użytkownik sam decyduje o commicie i wysłaniu zmian.

## Testy

```bash
python -B -m unittest discover -s tests -v
```
