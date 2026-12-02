[ordered]@{
    "build" = {
        param([bool][switch]$noRestore)

        $a = @()
        if ($noRestore) {
            $a += "--no-restore"
        }
        dotnet build @a
    }

    "api" = @{
        description = "API settings in .env (dotenv template)"
        _settings   = @{ process = "options" }
        _template   = "dotenv:.env"
        options     = [ordered]@{
            local = @{
                "API_URL" = "http://localhost:5000"
                "API_KEY" = "dev-key"
            }
            prod  = @{
                "API_URL" = "https://api.example.com"
                "API_KEY" = "prod-key"
            }
        }
    }

    "setup" = [ordered]@{
        description  = "Example multi-step process with durable state"
        _settings    = @{ process = "steps" }

        "create-dir" = {
            New-Item -ItemType Directory -Path "out" -Force | Out-Null
            Write-Host "created out/"
        }

        "write-file" = {
            "hello from qbuild" | Set-Content -Path "out/hello.txt"
            Write-Host "wrote out/hello.txt"
        }

        "verify"     = {
            if (!(Test-Path "out/hello.txt")) {
                throw "out/hello.txt is missing"
            }
            Write-Host "verified out/hello.txt"
        }
    }
    "test" = @{
        description = "Run the pytest suite in the Docker test container via docker exec. Builds the image and starts the container if needed."
        exec        = {
            $container = "ha-multithermostat-test"
            $image     = "ha-multithermostat-test"

            if (-not (docker image inspect $image 2>$null)) {
                docker build -t $image .
                if ($LASTEXITCODE -ne 0) { throw "docker build failed" }
            }

            $running = docker ps -q -f "name=^$container$"
            if (-not $running) {
                docker rm -f $container 2>$null | Out-Null
                docker run -d --name $container -v "${PWD}:/workspace" $image | Out-Null
                if ($LASTEXITCODE -ne 0) { throw "docker run failed" }
            }

            docker exec -w /workspace $container pytest -q tests
            if ($LASTEXITCODE -ne 0) { throw "tests failed (exit $LASTEXITCODE)" }
        }
    }}
