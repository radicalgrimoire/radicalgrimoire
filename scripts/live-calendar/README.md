# ライブ公演カレンダー

[`calender/tours.csv`](../../calender/tours.csv) に、公演時間と公開公演情報ページの
HTTPS URL を1行ずつ設定します。時間は正の整数で、開演からの時間数です。

```csv
2,https://sumika-atticroom.com/s/n62/ticket/detail/ticket261213
3,https://alexandros.jp/contents/1124115
```

上記の2行目は追加例です。CSVには他のURLも追加でき、空行と `#` で始まる
コメント行は無視されます。同じURLの重複、空の設定、不正な行はエラーになります。
カンマを含むURLはCSVの規則に従いダブルクォートで囲んでください。

GitHub Actions の「Import live tour」は入力なしで手動実行でき、設定された全URLを
取り込みます。事前にリポジトリの Actions secrets に Gemini API キーを
`GEMINI_APIKEY` として登録してください。
公演情報の本文は抽出のため Google Gemini API に送信します。

sumika ATTiC ROOM のチケットページでは `calender/ics/sumika-<ticket ID>.ics`、
それ以外の URL では URL のハッシュを使った `calender/ics/tour-<hash>.ics` を生成し、実行した
ブランチにコミットします。再実行すると同じページのファイルを更新し、異なる
ページのカレンダーは保持します。sumika ATTiC ROOM のチケットページのクエリ文字列は
取り除きますが、それ以外ではクエリ文字列も URL として保存します。秘密情報を含む
URL は指定しないでください。
ファイルの Raw URL をカレンダーアプリに登録できます。以前の `calender/` 直下の
Raw URL を購読している場合は、移動先の `calender/ics/` の URL に変更してください。

公演は日本時間の開演時刻から設定した時間の予定として登録します。終了時刻は
公式発表ではなく仮設定です。開場時刻と元ページのURLは予定の説明欄に記録します。

予定のタイトルに公演名を追加したり、Googleカレンダーの場所を指定したりする場合は、
[`calender/local-venues.env`](../../calender/local-venues.env) に次の形式で記入します。
Googleの場所は地図で確認したものを記入してください。

GitHub Actions の「Update local venues」を手動実行すると、`calender/ics/` 内の
ICSから未登録のURL・日付を追加し、実行したブランチにコミットします。追加文字は空、
場所はICSの会場名を仮入力します。**Googleの場所として確認されたものではありません。**
既存行は変更・削除しません。同じURL・日付に異なる会場があるなど、1行に
決められない場合はエラーとなり、ファイルは更新しません。

「Import live tour」→「Update local venues」の順に実行し、追加された行の公演名と
Googleの場所を確認・編集してコミットした後、再度「Import live tour」を実行すると
ICSに反映されます。Googleカレンダーへの同期は別途実行してください。

```text
公演ページのURL|YYYY-MM-DD|追加文字|確認済みの施設名と住所
https://example.com/tour|2027-01-23|東京公演|東京ドーム, 東京都文京区後楽1-3-61
```

URLは `tours.csv` に指定した公演ページのものを使います。sumika ATTiC ROOM の
チケットページではクエリ文字列を除いて照合し、その他のURLではクエリ文字列も含めて
照合します。`|` は最初の3つだけを区切りとして扱い、Googleの場所にはカンマや `|`
をそのまま書けます。URLと追加文字には区切り文字の `|` を使用できません。

URLと日付が一致する公演のタイトルに、半角スペースを挟んで追加文字を
付けます。追加文字が空ならツアー名のままです。Googleの場所が空なら公式会場名を
使用します。指定があれば `LOCATION` にその場所を使い、公式の会場名は説明欄に残します。
同じURLと日付の公演には、会場が異なっていても同じ設定を適用します。
以前の「URL|日付|公式会場|Googleの場所」形式の行は、3項目目を公式会場ではなく
追加文字（不要なら空欄）に書き換えてください。形式を自動では判別できません。
未登録の公演は従来どおり公式の会場名を使用します。重複・不正な行がある場合は
エラーとなり、ICSを更新しません。対応表の日付に公演がない場合は無視します。
場所の認識はGoogleカレンダー側の検索結果に依存するため、生成後も確認してください。

## Googleカレンダーへの同期

Google Calendar APIを有効にし、サービスアカウントを用意します。同期先カレンダーを
サービスアカウントのメールアドレスに「予定の変更」権限で共有してください。
サービスアカウントのJSON鍵全体をリポジトリのActions secret
`CALENDAR_SERVICE_ACCOUNT_JSON` に登録し、同期先のカレンダーIDをActions variable
`CALENDAR_ID` に設定します。鍵はリポジトリに保存しないでください。

GitHub Actions の「Sync Google calendar」を手動実行すると、選択したブランチの
`calender/ics/` 直下にあるすべてのICSの予定を追加・更新します。この同期が作成した
予定のうちICSからなくなったものはGoogle側から削除します。それ以外の予定は削除しません。
別ブランチを選ぶとそのブランチのICSが正本となるため、通常は `main` を選んでください。
同期済み予定をGoogle側で編集しても次回同期時にICSの内容で上書きされます。
購読済みまたは手動登録済みの予定は別の予定となるため重複に注意してください。
ICSがない場合やいずれかのファイルが空・不正な場合、同期は失敗し削除しません。
繰り返し予定には対応していないため、そのようなICSもエラーになります。
最初は専用カレンダーで確認することを推奨します。同期は自動実行されません。

現在は、各公演に日時と開場・開演時刻を記載する形式と、上記 [Alexandros] の例の
ように日程・会場一覧と共通の開場・開演時刻を記載する形式を対象としています。
各公演の開場・開演は時刻の前後どちらに書かれていても照合できます。
すべてのサイトに対応しているわけではなく、別形式や
ログインが必要なページでは失敗します。

AI の抽出結果は元ページの公演日時と照合し、いずれかのURLで取得・解析に失敗した場合は
どの ICS も更新せず失敗します。CSVからURLを削除しても既存のICSは削除しません。
会場名は括弧の直前の空白や改行の違いを無視して照合します。
それでも年・会場などの誤認は完全には防げない
ため、取り込み後は公式ページと照合してください。AI の出力により再実行時の
結果が変わる場合もあります。

ローカル実行:

```powershell
pip install -r scripts\live-calendar\requirements.txt
$env:GEMINI_APIKEY = '<Gemini API key>'
python scripts\live-calendar\import_live_tour.py
python -m unittest discover -s scripts\live-calendar -p 'test_*.py'
```
