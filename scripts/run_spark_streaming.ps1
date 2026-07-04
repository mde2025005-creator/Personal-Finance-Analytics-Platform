$ProjectRoot = Split-Path -Parent $PSScriptRoot
Set-Location $ProjectRoot

. "$PSScriptRoot\setup_env.ps1"

spark-submit `
  --master local[*] `
  --conf "spark.local.dir=$env:SPARK_LOCAL_DIRS" `
  --conf "spark.sql.shuffle.partitions=2" `
  --packages "org.apache.spark:spark-sql-kafka-0-10_2.12:3.5.1,org.postgresql:postgresql:42.7.3" `
  spark\streaming_job.py
