$ProjectRoot = Split-Path -Parent $PSScriptRoot

$env:JAVA_HOME = "C:\Program Files\Eclipse Adoptium\jdk-17.0.19.10-hotspot"
$env:HADOOP_HOME = Join-Path $ProjectRoot ".hadoop"
$env:SPARK_HOME = Join-Path $ProjectRoot ".venv\Lib\site-packages\pyspark"
$env:PYSPARK_PYTHON = Join-Path $ProjectRoot ".venv\Scripts\python.exe"
$env:PYSPARK_DRIVER_PYTHON = $env:PYSPARK_PYTHON
$env:SPARK_LOCAL_DIRS = Join-Path $ProjectRoot ".spark-tmp"
$CheckpointPath = Join-Path $ProjectRoot "checkpoints\personal_finance_stream"
$env:CHECKPOINT_LOCATION = "file:///$($CheckpointPath -replace '\\', '/')"
$env:TEMP = Join-Path $ProjectRoot ".tmp"
$env:TMP = $env:TEMP
$DockerCli = "C:\Program Files\Docker\Docker\resources\bin"
$TesseractCli = "C:\Program Files\Tesseract-OCR"
$env:PATH = "$env:JAVA_HOME\bin;$env:HADOOP_HOME\bin;$env:SPARK_HOME\bin;$ProjectRoot\.venv\Scripts;$DockerCli;$TesseractCli;$env:PATH"

New-Item -ItemType Directory -Force -Path $env:SPARK_LOCAL_DIRS | Out-Null
New-Item -ItemType Directory -Force -Path $CheckpointPath | Out-Null
New-Item -ItemType Directory -Force -Path $env:TEMP | Out-Null

Write-Host "Environment ready for Personal Financer."
Write-Host "JAVA_HOME=$env:JAVA_HOME"
Write-Host "HADOOP_HOME=$env:HADOOP_HOME"
Write-Host "SPARK_HOME=$env:SPARK_HOME"
Write-Host "SPARK_LOCAL_DIRS=$env:SPARK_LOCAL_DIRS"
Write-Host "CHECKPOINT_LOCATION=$env:CHECKPOINT_LOCATION"
Write-Host "Docker CLI=$DockerCli"
Write-Host "Tesseract OCR=$TesseractCli"
