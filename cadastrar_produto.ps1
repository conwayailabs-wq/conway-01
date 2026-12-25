$dir = $PSScriptRoot
$lojas = "Mint Verdict","Plots Merchants","Passport Security","Monero Mining","x402 Commerce"
for ($i = 0; $i -lt $lojas.Count; $i++) { "$($i+1) - $($lojas[$i])" }
$n = [int](Read-Host "Numero da sua loja")
if ($n -lt 1 -or $n -gt $lojas.Count) { "Numero invalido"; return }
$nome = Read-Host "Nome do produto"
$preco = Read-Host "Preco (ex: 5 USDC)"
$link = Read-Host "Link da pagina de compra (https://...)"
if ($link -notmatch '^(https://|/)') { "O link precisa comecar com https://"; return }
$foto = (Read-Host "Arraste a foto para esta janela e aperte Enter").Trim(' ','"',"'",'&')
if (-not (Test-Path -LiteralPath $foto)) { "Foto nao encontrada"; return }
$tipo = @{ ".jpg"="jpeg"; ".jpeg"="jpeg"; ".png"="png"; ".webp"="webp" }[[IO.Path]::GetExtension($foto).ToLower()]
if (-not $tipo) { "Use foto jpg, png ou webp"; return }
$dataUrl = "data:image/$tipo;base64," + [Convert]::ToBase64String([IO.File]::ReadAllBytes($foto))
$arq = "$dir\frontend\city\produtos.js"
$dados = @{}
if (Test-Path $arq) {
  $j = ([IO.File]::ReadAllText($arq) -replace '^export default ','') | ConvertFrom-Json
  foreach ($x in $j.PSObject.Properties) { $dados[$x.Name] = @($x.Value) }
}
$loja = $lojas[$n-1]
$novo = @{ nome = $nome; preco = $preco; link = $link; foto = $dataUrl }
$dados[$loja] = @($dados[$loja] | Where-Object { $_ -and $_.nome -ne $nome }) + @($novo)
[IO.File]::WriteAllText($arq, "export default " + ($dados | ConvertTo-Json -Depth 5))
$p = "$dir\frontend\city\lojas_v2.js"
$t = [IO.File]::ReadAllText($p)
$a = 'const el = (tag, css, texto, pai) => {'
if (-not $t.Contains('/city/js/produtos.js')) {
  $carrega = 'try { const P = (await import("/city/js/produtos.js?t=" + Date.now())).default; for (const l of LOJAS) if (P[l.nome]) l.produtos = P[l.nome]; } catch (e) { console.warn(e); }'
  [IO.File]::WriteAllText($p, $t.Replace($a, "$carrega`n$a"))
}
$html = "$dir\frontend\conway_city_v2.html"
[IO.File]::WriteAllText($html, ([IO.File]::ReadAllText($html) -replace 'lojas_v2\.js\?v=\d+', "lojas_v2.js?v=$(Get-Date -Format yyyyMMddHHmmss)"))
Start-Process msedge "http://127.0.0.1:8000/city"
"PRODUTO CADASTRADO em $loja"