<#
KKB: testleri, benchmark'ı ve izleme sayfasını Windows Görev Zamanlayıcısı ile çalıştırır.

Görevler pythonw ile (pencere açmadan) çalışır; SSH oturumu kapansa da, onları başlatan bilgisayar
kapansa da devam eder. Benchmark ve izleme görevleri oturum açılınca kendiliğinden yeniden başlar, benchmark
aynı klasörde kaldığı yerden devam eder.

  powershell -ExecutionPolicy Bypass -File scripts\windows\kkb_tasks.ps1 -Action setup
  powershell -ExecutionPolicy Bypass -File scripts\windows\kkb_tasks.ps1 -Action monitor
  powershell -ExecutionPolicy Bypass -File scripts\windows\kkb_tasks.ps1 -Action tests
  powershell -ExecutionPolicy Bypass -File scripts\windows\kkb_tasks.ps1 -Action benchmark -RunName dev_v1
  powershell -ExecutionPolicy Bypass -File scripts\windows\kkb_tasks.ps1 -Action benchmark -RunName dev_v1 -Iterations "0 1 2 3 4"
  powershell -ExecutionPolicy Bypass -File scripts\windows\kkb_tasks.ps1 -Action status
  powershell -ExecutionPolicy Bypass -File scripts\windows\kkb_tasks.ps1 -Action sync      # GitHub'dan güncelle
  powershell -ExecutionPolicy Bypass -File scripts\windows\kkb_tasks.ps1 -Action stop -Task benchmark
#>
param(
    [ValidateSet("setup", "tests", "benchmark", "monitor", "stop", "status", "remove", "sync")]
    [string]$Action = "status",
    [string]$RunName = "",
    [ValidateSet("dev", "test", "all")]
    [string]$Split = "dev",
    # "-File" ile verilen "0,1,2,3,4" dizi olmaz, metin gelir; metin olarak alıp ayrıştırılır.
    [string]$Iterations = "1 2 3 4",
    [int]$Limit = 0,
    [switch]$Thinking,
    [switch]$SkipTests,
    [switch]$ConfirmTest,
    [int]$Port = 8501,
    [ValidateSet("benchmark", "tests", "monitor", "all")]
    [string]$Task = "all"
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$Runs = Join-Path $Root "outputs\benchmark"
$Prefix = "KKB"
$Names = @{ benchmark = "$Prefix Benchmark"; tests = "$Prefix Tests"; monitor = "$Prefix Monitor"; sync = "$Prefix Sync" }
$FirewallRule = "KKB Monitor (Tailscale)"
$TailscaleRange = "100.64.0.0/10"
$User = [Security.Principal.WindowsIdentity]::GetCurrent().Name

function Get-Python {
    $venv = Join-Path $Root ".venv\Scripts\python.exe"
    if (Test-Path $venv) { return $venv }
    $found = Get-Command python -All -ErrorAction SilentlyContinue |
        Where-Object { $_.Source -notlike "*WindowsApps*" } | Select-Object -First 1
    if (-not $found) { throw "Python bulunamadı (.venv yok, PATH'te de yok)." }
    return $found.Source
}

function Get-PythonW {
    $pythonw = Join-Path (Split-Path -Parent (Get-Python)) "pythonw.exe"
    if (-not (Test-Path $pythonw)) { throw "pythonw.exe bulunamadı: $pythonw" }
    return $pythonw
}

function Register-KkbTask([string]$Key, [string]$Arguments, [switch]$AtLogon) {
    $name = $Names[$Key]
    $action = New-ScheduledTaskAction -Execute (Get-PythonW) -Argument $Arguments -WorkingDirectory $Root
    # Süre sınırı yok; hata ile biterse (ör. model uç noktası uzun süre yok) 10 dk sonra en fazla 3 kez yeniden.
    $settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
        -StartWhenAvailable -ExecutionTimeLimit ([TimeSpan]::Zero) -MultipleInstances IgnoreNew `
        -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 10)
    $principal = New-ScheduledTaskPrincipal -UserId $User -LogonType Interactive -RunLevel Limited
    $task = @{ TaskName = $name; Action = $action; Settings = $settings; Principal = $principal; Force = $true
               Description = "KKB ($Key) · $Root" }
    if ($AtLogon) { $task.Trigger = New-ScheduledTaskTrigger -AtLogOn -User $User }
    Register-ScheduledTask @task | Out-Null
    Start-ScheduledTask -TaskName $name
    Write-Output "Başlatıldı: $name"
}

function Get-TailscaleIp {
    $exe = (Get-Command tailscale -ErrorAction SilentlyContinue).Source
    if (-not $exe) { $exe = "C:\Program Files\Tailscale\tailscale.exe" }
    try { return ((& $exe ip -4) | Select-Object -First 1).Trim() } catch { return $null }
}

function Stop-KkbTask([string]$Key) {
    $name = $Names[$Key]
    if (Get-ScheduledTask -TaskName $name -ErrorAction SilentlyContinue) {
        Stop-ScheduledTask -TaskName $name
        Write-Output "Durduruldu: $name"
    }
    # Görev durunca pytest gibi alt süreçler açık kalabilir.
    $pattern = @{ benchmark = "52_remote_run"; tests = "52_remote_run"; monitor = "54_monitor|monitor_app" }[$Key]
    Get-CimInstance Win32_Process -Filter "Name like 'python%'" |
        Where-Object { $_.CommandLine -match $pattern -or ($Key -ne "monitor" -and $_.CommandLine -match "pytest" -and
                       $_.CommandLine -match [regex]::Escape("junitxml=$Runs")) } |
        ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue
                         Write-Output "  süreç kapatıldı: $($_.ProcessId)" }
}

function Show-RunStatus {
    if (-not (Test-Path $Runs)) { Write-Output "Koşu klasörü yok."; return }
    $latest = Get-ChildItem $Runs -Directory | Where-Object { Test-Path (Join-Path $_.FullName "status.json") } |
        Sort-Object { (Get-Item (Join-Path $_.FullName "status.json")).LastWriteTime } -Descending |
        Select-Object -First 1
    if (-not $latest) { Write-Output "Durum dosyası olan koşu yok."; return }
    $s = Get-Content (Join-Path $latest.FullName "status.json") -Raw -Encoding UTF8 | ConvertFrom-Json
    $age = [int]((Get-Date).ToUniversalTime() - ([DateTimeOffset]::Parse($s.updated_at)).UtcDateTime).TotalSeconds
    Write-Output ""
    Write-Output "Son koşu : $($latest.Name)"
    Write-Output "Durum    : $($s.state) · aşama $($s.phase) · $age sn önce güncellendi"
    Write-Output "İlerleme : $($s.turns_done) / $($s.turns_total) tur (%$($s.percent)) · hata $($s.errors) · yeniden deneme $($s.retries)"
    if ($s.current) { Write-Output "Şu an    : iter $($s.current.iteration) · $($s.current.item) · tur $($s.current.turn)/$($s.current.turns)" }
    if ($s.eta_at) { Write-Output "Bitiş    : $(([DateTimeOffset]::Parse($s.eta_at)).LocalDateTime.ToString('dd.MM HH:mm')) (tahmini)" }
    if ($s.tests) { Write-Output "Testler  : $($s.tests.state) · $($s.tests.passed) geçti, $([int]$s.tests.failures + [int]$s.tests.errors) kaldı" }
    if ($s.message) { Write-Output "Mesaj    : $($s.message)" }
}

switch ($Action) {
    "setup" {
        $python = Get-Python
        Write-Output "Proje  : $Root"
        Write-Output "Python : $python ($(& $python --version))"
        & $python -m pip install --quiet --disable-pip-version-check -r (Join-Path $Root "requirements.txt")
        if ($LASTEXITCODE -ne 0) { throw "pip install başarısız" }
        Write-Output "Bağımlılıklar tamam."
        if (-not (Get-NetFirewallRule -DisplayName $FirewallRule -ErrorAction SilentlyContinue)) {
            New-NetFirewallRule -DisplayName $FirewallRule -Direction Inbound -Action Allow -Protocol TCP `
                -LocalPort $Port -RemoteAddress $TailscaleRange -Profile Any | Out-Null
            Write-Output "Güvenlik duvarı kuralı eklendi: $Port/TCP yalnızca Tailscale adreslerinden ($TailscaleRange)."
        } else { Write-Output "Güvenlik duvarı kuralı zaten var." }
        # Pencere açılıp kimse yanıtlamazsa Windows python için ENGELLEME kuralı yazar; engelleme izne üstün gelir.
        $blocks = Get-NetFirewallRule -Direction Inbound -Action Block -Enabled True -ErrorAction SilentlyContinue |
            Where-Object { ($_ | Get-NetFirewallApplicationFilter).Program -match "python" }
        if ($blocks) { Write-Output "UYARI: python için engelleme kuralları var: $(($blocks.DisplayName | Sort-Object -Unique) -join ', ')" }
        Write-Output "Tailscale IP: $(Get-TailscaleIp)"
    }
    "monitor" {
        Stop-KkbTask monitor
        Register-KkbTask monitor "`"$Root\scripts\54_monitor.py`" --port $Port" -AtLogon
        $ip = Get-TailscaleIp
        Write-Output "İzleme: http://$($ip):$Port  (günlük: outputs\monitor\monitor.log)"
    }
    "tests" {
        $name = if ($RunName) { $RunName } else { "tests_" + (Get-Date -Format "yyyyMMdd_HHmmss") }
        Register-KkbTask tests "`"$Root\scripts\52_remote_run.py`" --tests-only --run-dir `"$Runs\$name`""
        Write-Output "Klasör: $Runs\$name"
    }
    "benchmark" {
        if (-not $RunName) { throw "-RunName ver (aynı adla tekrar başlatınca kaldığı yerden devam eder), ör. -RunName dev_v1" }
        if ($Split -ne "dev" -and -not $ConfirmTest) { throw "Kilitli test seti için -ConfirmTest gerekir." }
        $numbers = @($Iterations -split "[,\s]+" | Where-Object { $_ })
        if (-not $numbers -or ($numbers | Where-Object { $_ -notmatch "^[0-6]$" })) {
            throw "-Iterations yalnız 0-6 arası sayılar alır, ör. -Iterations `"0 1 2 3 4 5 6`""
        }
        $arguments = "`"$Root\scripts\52_remote_run.py`" --run-dir `"$Runs\$RunName`" --split $Split --iterations $($numbers -join ' ')"
        if ($Limit -gt 0) { $arguments += " --limit $Limit" }
        if ($Thinking) { $arguments += " --thinking" }
        if ($SkipTests) { $arguments += " --skip-tests" }
        if ($ConfirmTest) { $arguments += " --confirm-test" }
        Register-KkbTask benchmark $arguments -AtLogon
        Write-Output "Klasör: $Runs\$RunName"
        Write-Output "Oturum açılınca kendiliğinden devam eder; bitince görevi kaldırmak için: -Action remove -Task benchmark"
    }
    "stop" {
        $keys = if ($Task -eq "all") { @("benchmark", "tests", "monitor") } else { @($Task) }
        foreach ($key in $keys) { Stop-KkbTask $key }
    }
    "remove" {
        $keys = if ($Task -eq "all") { @("benchmark", "tests", "monitor") } else { @($Task) }
        foreach ($key in $keys) {
            Stop-KkbTask $key
            if (Get-ScheduledTask -TaskName $Names[$key] -ErrorAction SilentlyContinue) {
                Unregister-ScheduledTask -TaskName $Names[$key] -Confirm:$false
                Write-Output "Kaldırıldı: $($Names[$key])"
            }
        }
    }
    "sync" {
        # Git'in kimlik kasası yalnız oturum açmış kullanıcının oturumunda açık (SSH'ta değil); güncellemeyi o yapar.
        Register-KkbTask sync "`"$Root\scripts\56_sync.py`""
        $log = Join-Path $Root "outputs\sync.log"
        $started = Get-Date
        do {
            Start-Sleep -Seconds 2
            $state = (Get-ScheduledTask -TaskName $Names.sync).State
        } while ($state -eq "Running" -and ((Get-Date) - $started).TotalSeconds -lt 300)
        if ((Test-Path $log) -and (Get-Item $log).LastWriteTime -ge $started.AddSeconds(-5)) {
            Get-Content $log -Encoding UTF8
        } else { Write-Output "Güncelleme sonucu okunamadı (görev: $state)." }
    }
    "status" {
        foreach ($key in @("benchmark", "tests", "monitor")) {
            $task = Get-ScheduledTask -TaskName $Names[$key] -ErrorAction SilentlyContinue
            if ($task) {
                $info = $task | Get-ScheduledTaskInfo
                Write-Output ("{0,-15} {1,-8} son çalışma {2} · sonuç {3}" -f $Names[$key], $task.State,
                              $info.LastRunTime, $info.LastTaskResult)
            } else { Write-Output ("{0,-15} yok" -f $Names[$key]) }
        }
        $listening = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue
        if ($listening) { Write-Output "İzleme  : http://$(Get-TailscaleIp):$Port (dinliyor: $($listening.LocalAddress -join ', '))" }
        else { Write-Output "İzleme  : kapalı" }
        Show-RunStatus
    }
}
