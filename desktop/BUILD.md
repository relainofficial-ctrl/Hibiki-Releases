# UPDATE 22 開発用

リポジトリ直下からWindows PowerShellで実行します。Windows 11 x64、Python 3.12、OpenSSH Clientを利用します。テスト専用環境を使い、本番設定は読み込ませないでください。Botのテストは別の仮想環境で requirements.txt を導入して python -m unittest discover -s tests -v を使用します。

```powershell
py -3.12 -m venv .manager-venv
$py = (Resolve-Path .manager-venv\Scripts\python.exe).Path
& $py -m pip install -r desktop/requirements.txt
$env:PYTHONPATH = (Get-Location).Path
& $py -m unittest discover -s desktop -v
& $py desktop/check_async.py
& $py desktop/integration19.py
& $py desktop/native_check.py
& $py desktop/capture.py MANAGER_SCREENSHOTS
New-Item -ItemType Directory -Force package/TEST_RESULTS
Copy-Item MANAGER_USER_GUIDE.md package
& $py desktop/package_check.py dist/HibikiManager package
```

desktop はBotの配布許可リスト外です。署名済みBot本体のリリースは別工程です。公開関連の試験はテスト専用一時ディレクトリの使い捨て鍵を使用します。
