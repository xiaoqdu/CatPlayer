# 用 GitHub REST API 发布一个版本（源码提交 + tag + Release + 上传安装包）
#
# 为什么不用 git push：部分网络环境下 github.com 的 443 会被阻断，但
# api.github.com / uploads.github.com 是通的。这个脚本全程走 API，不依赖 git 协议。
#
# 用法：
#   pwsh -File packaging\publish_github.ps1 -Tag v1.0.0 `
#        -Repo xiaoqdu/CatPlayer `
#        -NotesFile RELEASE_NOTES.md `
#        -AssetDir dist\release\v1.0.0
#
# 令牌从 git 凭据管理器读取（git credential fill），也可以用环境变量 GITHUB_TOKEN 覆盖。
# 提交内容以 .gitignore 为准：只上传 git 已跟踪的文件，不会带上 cookie / 歌单 / 依赖。

param(
    [Parameter(Mandatory = $true)][string]$Tag,
    [string]$Repo = 'xiaoqdu/CatPlayer',
    [string]$NotesFile = 'RELEASE_NOTES.md',
    [string]$AssetDir = ''
)

$ErrorActionPreference = 'Stop'
$ROOT = Split-Path -Parent $PSScriptRoot
Set-Location $ROOT

$tok = $env:GITHUB_TOKEN
if (-not $tok) {
    $cred = ("protocol=https`nhost=github.com`n`n" | git credential fill 2>$null)
    $tok = (($cred | Select-String '^password=').Line -replace '^password=', '').Trim()
}
if (-not $tok) { throw '拿不到 GitHub 令牌：请设 GITHUB_TOKEN 或在凭据管理器里存 github.com 的凭据' }

$H = @{ Authorization = "token $tok"; 'User-Agent' = 'catplayer-release'; Accept = 'application/vnd.github+json' }
$api = "https://api.github.com/repos/$Repo"
$upload = "https://uploads.github.com/repos/$Repo"

function Api($method, $url, $obj) {
    if ($null -ne $obj) {
        $json = $obj | ConvertTo-Json -Depth 10 -Compress
        return Invoke-RestMethod -Uri $url -Method $method -Headers $H -TimeoutSec 300 `
            -Body ([Text.Encoding]::UTF8.GetBytes($json)) -ContentType 'application/json; charset=utf-8'
    }
    return Invoke-RestMethod -Uri $url -Method $method -Headers $H -TimeoutSec 300
}

# 1) 远端当前 main 的提交（新仓库可能为空）
$parent = $null
try { $parent = (Api 'Get' "$api/git/ref/heads/main").object.sha } catch { $parent = $null }
Write-Host "远端 main: $(if ($parent) { $parent } else { '空仓库' })"

# 2) 逐文件上传 blob
$files = git ls-files
Write-Host "上传 $($files.Count) 个文件 ..."
$entries = @()
foreach ($f in $files) {
    $b64 = [Convert]::ToBase64String([IO.File]::ReadAllBytes((Join-Path $ROOT $f)))
    $sha = $null
    for ($i = 0; $i -lt 3 -and -not $sha; $i++) {
        try { $sha = (Api 'Post' "$api/git/blobs" @{ content = $b64; encoding = 'base64' }).sha }
        catch { Start-Sleep 2 }
    }
    if (-not $sha) { throw "上传失败：$f" }
    $entries += @{ path = $f; mode = '100644'; type = 'blob'; sha = $sha }
}

# 3) tree -> commit -> 更新 main
$tree = (Api 'Post' "$api/git/trees" @{ tree = $entries }).sha
$msg = "release: $Tag"
if (Test-Path $NotesFile) { $msg += "`n`n" + ((Get-Content $NotesFile -Raw -Encoding utf8).Trim()) }
$commitBody = @{ message = $msg; tree = $tree }
if ($parent) { $commitBody.parents = @($parent) }
$commit = (Api 'Post' "$api/git/commits" $commitBody).sha
if ($parent) {
    Api 'Patch' "$api/git/refs/heads/main" @{ sha = $commit; force = $true } | Out-Null
} else {
    Api 'Post' "$api/git/refs" @{ ref = 'refs/heads/main'; sha = $commit } | Out-Null
}
Write-Host "main -> $commit"

# 4) tag
try {
    $tagObj = (Api 'Post' "$api/git/tags" @{
            tag = $Tag; message = "CatPlayer $Tag"; object = $commit; type = 'commit' }).sha
    Api 'Post' "$api/git/refs" @{ ref = "refs/tags/$Tag"; sha = $tagObj } | Out-Null
    Write-Host "tag $Tag -> $tagObj"
} catch { Write-Host "tag 已存在，跳过" }

# 5) Release + 资产
$notes = if (Test-Path $NotesFile) { Get-Content $NotesFile -Raw -Encoding utf8 } else { "CatPlayer $Tag" }
try {
    $rel = Api 'Post' "$api/releases" @{
        tag_name = $Tag; name = "CatPlayer $Tag"; body = $notes; draft = $false; prerelease = $false }
} catch {
    $rel = Api 'Get' "$api/releases/tags/$Tag"
}
Write-Host "Release: $($rel.html_url)"

if ($AssetDir -and (Test-Path $AssetDir)) {
    $have = @()
    try { $have = (Api 'Get' "$api/releases/$($rel.id)/assets").name } catch { }
    foreach ($f in Get-ChildItem $AssetDir -File) {
        if ($have -contains $f.Name) { Write-Host "已有，跳过 $($f.Name)"; continue }
        Write-Host "上传 $($f.Name) ($([math]::Round($f.Length/1MB,1)) MB) ..."
        $r = Invoke-RestMethod -Uri "$upload/releases/$($rel.id)/assets?name=$($f.Name)" -Method Post `
            -Headers $H -InFile $f.FullName -ContentType 'application/octet-stream' -TimeoutSec 1800
        Write-Host "  -> $($r.state)"
    }
}

Write-Host "`n完成：$($rel.html_url)"