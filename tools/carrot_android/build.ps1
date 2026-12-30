[CmdletBinding(DefaultParameterSetName='Debug')]
param(
  [switch]$Cockpit,
  [Parameter(ParameterSetName='Debug')][switch]$TestPackage,
  [string]$Sdk = "$env:LOCALAPPDATA\Android\Sdk",
  [string]$BuildTools = "35.0.0",
  [string]$Platform = "android-36",
  [string]$Jdk = $env:JAVA_HOME,
  [Parameter(Mandatory=$true)][string]$OutputApk,
  [Parameter(Mandatory=$true,ParameterSetName='Debug')][string]$DebugKeystore,
  [Parameter(Mandatory=$true,ParameterSetName='Release')][string]$SigningKeystore,
  [Parameter(ParameterSetName='Release')][string]$SigningAlias = 'carrotassist',
  [Parameter(ParameterSetName='Release')][string]$SigningPasswordEnv = 'CARROT_ASSIST_SIGNING_PASSWORD'
)
$ErrorActionPreference = 'Stop'
if (!$Jdk) {
  $javaProperty = (& java -XshowSettings:properties -version 2>&1 | ForEach-Object { "$_" } | Select-String '^\s*java.home = ').ToString()
  $Jdk = ($javaProperty -replace '^\s*java.home = ','').Trim()
}
$javaExe = Join-Path $Jdk 'bin\java.exe'
$javacExe = Join-Path $Jdk 'bin\javac.exe'
$jarExe = Join-Path $Jdk 'bin\jar.exe'
$keytoolExe = Join-Path $Jdk 'bin\keytool.exe'
$sourceRoot = $PSScriptRoot
$buildRoot = Join-Path $sourceRoot ('build\' + [Guid]::NewGuid().ToString('N'))
$classes = Join-Path $buildRoot 'classes'
$dex = Join-Path $buildRoot 'dex'
$testClasses = Join-Path $buildRoot 'tests'
$platformJar = Join-Path $Sdk "platforms\$Platform\android.jar"
$bin = Join-Path $Sdk "build-tools\$BuildTools"
New-Item -ItemType Directory -Force $classes,$dex,$testClasses | Out-Null
function Assert-Exit([string]$step) { if ($LASTEXITCODE -ne 0) { throw "$step failed: $LASTEXITCODE" } }
$coreSources = @((Join-Path $sourceRoot 'src\me\shind0\carrotweb\DiscoveryPolicy.java'), (Join-Path $sourceRoot 'src\me\shind0\carrotweb\DeviceProbe.java'))
& $javacExe -encoding UTF-8 -d $testClasses (Join-Path $sourceRoot 'src\me\shind0\carrotweb\UiText.java') (Join-Path $sourceRoot 'tests\UiTextTest.java')
Assert-Exit 'Compile native language checks'
& $javaExe -cp $testClasses UiTextTest
Assert-Exit 'Native language checks'
& $javacExe -encoding UTF-8 -d $testClasses (Join-Path $sourceRoot 'src/me/shind0/carrotweb/SpeechModelPolicy.java') (Join-Path $sourceRoot 'tests/SpeechModelPolicyTest.java')
Assert-Exit 'Compile speech model checks'
& $javaExe -cp $testClasses me.shind0.carrotweb.SpeechModelPolicyTest
Assert-Exit 'Speech model checks'
& $javacExe -encoding UTF-8 -d $testClasses @coreSources (Join-Path $sourceRoot 'tests\DiscoveryTest.java')
Assert-Exit 'Compile discovery checks'
& $javaExe -cp $testClasses DiscoveryTest
Assert-Exit 'Discovery checks'
& $javacExe -encoding UTF-8 -d $testClasses (Join-Path $sourceRoot 'src\me\shind0\carrotweb\UpdatePolicy.java') (Join-Path $sourceRoot 'tests\UpdatePolicyTest.java')
Assert-Exit 'Compile update policy checks'
& $javaExe -cp $testClasses UpdatePolicyTest
Assert-Exit 'Update policy checks'
& $javacExe -encoding UTF-8 -cp $testClasses -d $testClasses (Join-Path $sourceRoot 'src\me\shind0\carrotweb\ConnectionPolicy.java') (Join-Path $sourceRoot 'tests\ConnectionPolicyTest.java')
Assert-Exit 'Compile connection policy checks'
& $javaExe -cp $testClasses ConnectionPolicyTest
Assert-Exit 'Connection policy checks'
& $javacExe -encoding UTF-8 -cp $testClasses -d $testClasses (Join-Path $sourceRoot 'src\me\shind0\carrotweb\LegacyOriginHints.java') (Join-Path $sourceRoot 'tests\LegacyOriginHintsTest.java')
Assert-Exit 'Compile legacy origin checks'
& $javaExe -cp $testClasses LegacyOriginHintsTest
Assert-Exit 'Legacy origin checks'
& $javacExe -encoding UTF-8 -d $testClasses (Join-Path $sourceRoot 'src/me/shind0/carrotweb/ChineseVoice.java') (Join-Path $sourceRoot 'src/me/shind0/carrotweb/SpokenCruise.java') (Join-Path $sourceRoot 'src/me/shind0/carrotweb/LocalCommand.java') (Join-Path $sourceRoot 'src/me/shind0/carrotweb/SpokenSetting.java') (Join-Path $sourceRoot 'tests/LocalCommandTest.java')
Assert-Exit 'Compile local voice checks'
& $javaExe -cp $testClasses me.shind0.carrotweb.LocalCommandTest
Assert-Exit 'Local voice checks'
& $javacExe -encoding UTF-8 -cp $testClasses -d $testClasses (Join-Path $sourceRoot 'tests/ChineseVoiceTest.java')
Assert-Exit 'Compile Chinese voice checks'
& $javaExe -cp $testClasses me.shind0.carrotweb.ChineseVoiceTest
Assert-Exit 'Chinese voice checks'
& $javacExe -encoding UTF-8 -d $testClasses (Join-Path $sourceRoot 'src/me/shind0/carrotweb/CarGesture.java') (Join-Path $sourceRoot 'tests/CarGestureTest.java')
Assert-Exit 'Compile car gesture checks'
& $javaExe -cp $testClasses CarGestureTest
Assert-Exit 'Car gesture checks'
& $javacExe -encoding UTF-8 -d $testClasses (Join-Path $sourceRoot 'src/me/shind0/carrotweb/SettingRules.java') (Join-Path $sourceRoot 'tests/SettingRulesTest.java')
Assert-Exit 'Compile setting checks'
& $javaExe -cp $testClasses SettingRulesTest
Assert-Exit 'Setting checks'
& $javacExe -encoding UTF-8 -cp $platformJar -d $testClasses (Join-Path $sourceRoot 'src/me/shind0/carrotweb/NavVoice.java') (Join-Path $sourceRoot 'src/me/shind0/carrotweb/NowPlaying.java') (Join-Path $sourceRoot 'src/me/shind0/carrotweb/MusicAccess.java') (Join-Path $sourceRoot 'tests/NavVoiceTest.java')
Assert-Exit 'Compile navigation voice checks'
& $javaExe -cp "$testClasses;$platformJar" NavVoiceTest
Assert-Exit 'Navigation voice checks'

$aapt = Join-Path $bin 'aapt2.exe'
$resources = Join-Path $buildRoot 'resources.zip'
& $aapt compile --dir (Join-Path $sourceRoot 'res') -o $resources
Assert-Exit 'Compile resources'
$unsigned = Join-Path $buildRoot 'unsigned.apk'
$manifest = Join-Path $sourceRoot $(if ($Cockpit) { 'AndroidManifest.cockpit.xml' } else { 'AndroidManifest.xml' })
$linkArgs = @()
$libraryJars = @()
$sourceFolders = @((Join-Path $sourceRoot 'src'))
if ($TestPackage) {
  if (!$Cockpit) { throw 'The test package is a cockpit' }
  # Installs beside the released cockpit, which has another signing key
  $text = [IO.File]::ReadAllText($manifest).Replace('me.shind0.carrotweb.tw.cockpit','me.shind0.carrotweb.tw.cockpit.dev').Replace('android:label="Formosa ','android:label="TEST Formosa ')
  $manifest = Join-Path $buildRoot 'AndroidManifest.xml'
  [IO.File]::WriteAllText($manifest,$text)
  $linkArgs += '--debug-mode'
}
if ($Cockpit) {
  # Android Auto: the official libraries, checked against the hashes in car-libs/libraries.txt
  $libraryCache = Join-Path $sourceRoot 'build\car-libs'
  $unpacked = Join-Path $buildRoot 'car-libs'
  New-Item -ItemType Directory -Force $libraryCache,$unpacked | Out-Null
  $packages = @()
  Add-Type -AssemblyName System.IO.Compression.FileSystem
  foreach ($line in Get-Content -Encoding utf8 (Join-Path $sourceRoot 'car-libs\libraries.txt')) {
    if (!$line -or $line.StartsWith('#')) { continue }
    $hash,$url = $line -split '\s+',2
    $file = Join-Path $libraryCache ($url -split '/')[-1]
    if (!(Test-Path -LiteralPath $file) -or (Get-FileHash -LiteralPath $file -Algorithm SHA256).Hash -ne $hash) {
      & curl.exe -fsSL --retry 3 -o $file $url
      Assert-Exit "Download $url"
      if ((Get-FileHash -LiteralPath $file -Algorithm SHA256).Hash -ne $hash) { Remove-Item -LiteralPath $file; throw "Library hash mismatch: $url" }
    }
    if ($file.EndsWith('.jar')) { $libraryJars += $file; continue }
    $name = [IO.Path]::GetFileNameWithoutExtension($file)
    $folder = Join-Path $unpacked $name
    [System.IO.Compression.ZipFile]::ExtractToDirectory($file,$folder)
    if (Test-Path "$folder\classes.jar") { Move-Item "$folder\classes.jar" "$unpacked\$name.jar"; $libraryJars += "$unpacked\$name.jar" }
    $packages += ([xml](Get-Content -Raw -Encoding utf8 "$folder\AndroidManifest.xml")).manifest.package
    if ((Test-Path "$folder\res") -and (Get-ChildItem "$folder\res" -Recurse -File)) {
      & $aapt compile --dir "$folder\res" -o "$unpacked\$name.zip"
      Assert-Exit "Compile resources of $name"
      $linkArgs += @('-R',"$unpacked\$name.zip")
    }
  }
  $carResources = Join-Path $buildRoot 'car-resources.zip'
  & $aapt compile --dir (Join-Path $sourceRoot 'res-car') -o $carResources
  Assert-Exit 'Compile car resources'
  $generated = Join-Path $buildRoot 'generated'
  New-Item -ItemType Directory -Force $generated | Out-Null
  $linkArgs += @('-R',$carResources,'--auto-add-overlay','--java',$generated,'--custom-package','me.shind0.carrotweb','--extra-packages',($packages -join ':'))
  $sourceFolders += @((Join-Path $sourceRoot 'src-car'),$generated)
}
$assetArgs = @()
if ($Cockpit) {
  $webAssets = Join-Path $sourceRoot '../../openpilot/selfdrive/carrot/web/assets'
  $localModels = Join-Path $buildRoot 'assets'
  New-Item -ItemType Directory -Force (Join-Path $localModels 'showroom') | Out-Null
  $modelFiles = @('road-models-v1.glb','ego-cuv-v1.glb','scene-extras-v1.bin','showroom/CREDITS.md')
  $catalog = Get-Content -Raw -Encoding utf8 (Join-Path $webAssets 'showroom/catalog.json') | ConvertFrom-Json
  foreach ($id in $catalog.PSObject.Properties.Name) {
    if ($id -cnotmatch '^[a-z0-9]{2,20}$') { throw "Invalid display model ID" }
    $modelFiles += "showroom/$id.bin"
  }
  foreach ($file in $modelFiles) {
    Copy-Item -LiteralPath (Join-Path $webAssets $file) -Destination (Join-Path $localModels $file)
  }
  # Windows aapt2 can emit embedded backslashes for nested -A entries.
  # jar uses forward slashes, matching Android AssetManager paths.
  $assetArgs = @('-C', $buildRoot, 'assets')
}
& $aapt link -I $platformJar --manifest $manifest --min-sdk-version 26 --target-sdk-version 36 -o $unsigned @linkArgs $resources
Assert-Exit 'Link APK'
# A file for the list of sources: they no longer fit on a Windows command line
$sourceList = Join-Path $buildRoot 'sources.txt'
[IO.File]::WriteAllLines($sourceList,@($sourceFolders | ForEach-Object { Get-ChildItem -LiteralPath $_ -Filter '*.java' -Recurse } | ForEach-Object { '"' + $_.FullName.Replace('\','/') + '"' }))
$classPath = @($libraryJars + $classes) -join ';'
& $javacExe -source 8 -target 8 -encoding UTF-8 -bootclasspath "$platformJar;$(Join-Path $bin 'core-lambda-stubs.jar')" -classpath $classPath -d $classes "@$sourceList"
Assert-Exit 'Compile Android app'
$classJar = Join-Path $buildRoot 'classes.jar'
& $jarExe cf $classJar -C $classes .
Assert-Exit 'Package classes'
if ($Cockpit) {
  # R8 leaves out what the app does not use of the libraries
  $rules = @(Join-Path $sourceRoot 'car-libs\shrink.pro') + @(Get-ChildItem $unpacked -Filter 'proguard.txt' -Recurse | ForEach-Object FullName)
  $ruleArgs = @($rules | ForEach-Object { '--pg-conf'; $_ })
  & $javaExe -cp (Join-Path $bin 'lib\d8.jar') com.android.tools.r8.R8 --release --lib $platformJar --min-api 26 --output $dex @ruleArgs $classJar @libraryJars
} else {
  & (Join-Path $bin 'd8.bat') --lib $platformJar --min-api 26 --output $dex $classJar
}
Assert-Exit 'Dex app'
$dexArgs = @(Get-ChildItem $dex -Filter 'classes*.dex' | ForEach-Object { '-C'; $dex; $_.Name })
if ($Cockpit) {
  # The car library reads its version from this file and does not answer the car without it
  if (!(Test-Path (Join-Path $dex 'car-app-api.level'))) { throw 'Missing car-app-api.level' }
  $dexArgs += @('-C',$dex,'car-app-api.level')
}
& $jarExe uf $unsigned @dexArgs @assetArgs
Assert-Exit 'Add dex'
$aligned = Join-Path $buildRoot 'aligned.apk'
& (Join-Path $bin 'zipalign.exe') -f -p 4 $unsigned $aligned
Assert-Exit 'Align APK'
if ($PSCmdlet.ParameterSetName -eq 'Debug') {
  $DebugKeystore = [IO.Path]::GetFullPath($DebugKeystore)
  if (!(Test-Path -LiteralPath $DebugKeystore)) {
  New-Item -ItemType Directory -Force ([IO.Path]::GetDirectoryName($DebugKeystore)) | Out-Null
  & $keytoolExe -genkeypair -keystore $DebugKeystore -storepass android -keypass android -alias androiddebugkey -dname 'CN=Android Debug,O=Android,C=US' -keyalg RSA -keysize 2048 -validity 3650
  Assert-Exit 'Create local test signing key'
  }
  $SigningKeystore = $DebugKeystore
  $SigningAlias = 'androiddebugkey'
  $signingPassArg = 'pass:android'
} else {
  $SigningKeystore = [IO.Path]::GetFullPath($SigningKeystore)
  if (!(Test-Path -LiteralPath $SigningKeystore) -or ![Environment]::GetEnvironmentVariable($SigningPasswordEnv)) { throw 'Release signing key and password environment variable are required' }
  $signingPassArg = "env:$SigningPasswordEnv"
}
$OutputApk = [IO.Path]::GetFullPath($OutputApk)
New-Item -ItemType Directory -Force ([IO.Path]::GetDirectoryName($OutputApk)) | Out-Null
& (Join-Path $bin 'apksigner.bat') sign --ks $SigningKeystore --ks-key-alias $SigningAlias --ks-pass $signingPassArg --key-pass $signingPassArg --out $OutputApk $aligned
Assert-Exit 'Sign APK'
& (Join-Path $bin 'apksigner.bat') verify --verbose $OutputApk
Assert-Exit 'Verify signature'
if ($Cockpit) {
  Add-Type -AssemblyName System.IO.Compression.FileSystem
  $packageFile = [System.IO.Compression.ZipFile]::OpenRead($OutputApk)
  try {
    foreach ($file in $modelFiles) {
      $entry = $packageFile.GetEntry("assets/$file")
      if (!$entry) { throw "Missing cockpit asset $file" }
      $stream = $entry.Open()
      try { $packed = (Get-FileHash -InputStream $stream -Algorithm SHA256).Hash }
      finally { $stream.Dispose() }
      if ($packed -ne (Get-FileHash -LiteralPath (Join-Path $webAssets $file) -Algorithm SHA256).Hash) {
        throw "Cockpit asset hash mismatch $file"
      }
    }
  } finally { $packageFile.Dispose() }
}
Get-FileHash -LiteralPath $OutputApk -Algorithm SHA256
