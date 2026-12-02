param([string]$Label = "")
# one reading: SkyrimSE dedicated GPU memory (perf counter), system RAM in use, HrimlandSaga running
$sk = Get-Process SkyrimSE -ErrorAction SilentlyContinue | Select-Object -First 1
$ded = 0
if ($sk) {
    $c = Get-Counter "\GPU Process Memory(pid_$($sk.Id)*)\Dedicated Usage" -ErrorAction SilentlyContinue
    if ($c) { $ded = ($c.CounterSamples | Measure-Object CookedValue -Sum).Sum / 1MB }
}
$os = Get-CimInstance Win32_OperatingSystem
$used = ($os.TotalVisibleMemorySize - $os.FreePhysicalMemory) / 1MB
$tot = $os.TotalVisibleMemorySize / 1MB
$hs = @(Get-Process HrimlandSaga -ErrorAction SilentlyContinue).Count
"{0} | Skyrim dedicated VRAM {1:N0} MB | system RAM {2:N1}/{3:N1} GB | HrimlandSaga processes {4} | {5}" -f $Label, $ded, $used, $tot, $hs, (Get-Date -Format HH:mm:ss)
