<#
    The lab cycle manifest - the only place in the orchestrator that holds lab-specific knowledge.

    ONE PHASE PER LAB, sixteen of them, in the order issue #73 states: 1.2, 1.3, 2.1, 2.2, 2.3,
    3.1, 3.2, 3.3, 3.4, 4.1, 4.2, 4.3, 4.4, 5.1, 5.2, 5.3. That is the order the v0.8.0 live cycle
    ran and reported 16/16 green, so it is a measured order rather than a proposed one.

    Every argument below is checked against the target script's own parameter block by
    tests/LabCycle.Tests.ps1, and every .bicepparam in the repository must appear exactly once -
    as a phase's ParamFile or as an entry in CompileOnly carrying a reason. Add a parameter file
    to the repository without adding it here and that test fails; that is what makes the phase
    count a measured fact rather than a claim.

    COST. A phase's Cost is the cost its guide states (Amount in Currency per Hour, Day or Month,
    Source saying where), or None with the reason the guide states none. tools/Test-LabCost.ps1
    compares it with an estimate from the lab's parameter file and tools/lab-prices.json (#528),
    and with the guide's 'What This Lab Leaves Behind' section (#635): an Amount the guide gives as
    a sum lists the guide's figures in Parts, each stated there in the same currency.

    PATHS. 'Lab' is relative to the repository root. Every phase runs with its own scripts/ folder
    as the working directory.

    ARGUMENTS ARE SPARSE, AND DELIBERATELY SO. After the AVM conversion (PRs #84-#102) each lab
    ships a single bicep/parameters/main.bicepparam - lab 3.1 and lab 1.2 are the only exceptions -
    and no deploy script declares -TemplateParameterFile any more. Environment selection is a
    parameter with a default that already matches what the cycle wants, so most phases pass
    nothing at all. Passing a value equal to the script's own default would be four more places to
    keep agreeing about a name, so a phase names only what it actually needs to change:

      1.2  -SkipRoleAssignments
                         on Test-Lab only. The phase deploys the resource groups and not the
                         role assignments, so its validator checks only what the phase deployed.
      4.1  -All          deploys dev, prod and platform in one invocation. Its Test-Lab already
                         defaults to -Environment all, so the validator matches without an argument.
      5.1  -OpsEmail     mandatory on that script, and the only argument the orchestrator takes
                         from its caller. -Force answers the confirmation prompt.
      3.2, 5.2, 5.3      -Force, for the same reason.
      3.2  -SkipEncryption
                         on Deploy only: skips the 2 hour disk encryption the cycle does not need.
      5.2  -SkipSiteRecovery
                         on Deploy and Test-Lab: skips the 45 minute replication wait and its checks.
      Every skipped check is listed under NotRun below and in the report (#543).

    HOW A PHASE ANSWERS A PROMPT IT CANNOT BE GIVEN A SWITCH FOR. Lab 2.2's Deploy-Bicep.ps1 asks
    'Do you want to deploy Azure Bastion? (y/N)' through Read-Host and declares no -Force. It is
    the one prompt in the chain with no parameter behind it, so the phase answers it on stdin -
    see StdinAnswers. The answer is empty, which the script reads as 'no': Bastion is the single
    resource in this repository with a standing hourly cost (~$140/month), and an unattended cycle
    must not be the thing that starts it.

    Labs 3.2, 5.1, 5.2 and 5.3 used to need the same treatment. They no longer do - issues #103 and
    the module-5 work gave each of them a real -Force - so the workaround is down to one lab, and
    the moment 2.2 grows a -DeployBastion switch on its deploy script it can go entirely.

    HOW MUCH TO TRUST AN EDGE. DependsOn entries come from two sources and do not carry the same
    confidence, which matters when a live phase fails and someone has to decide whether the lab is
    wrong or the graph is.

      VERIFIED - a hard prerequisite gate was read in the lab's own deploy script, one that prints
      [ERROR] and exits 1. All of module 5, read on 2026-08-30 against this tree:
        5.1 gates on the platform resource group, on at least one lab-3.2 VM, and on a storage
            account in the platform group;
        5.2 gates on the platform resource group and on 5.1's Log Analytics workspace, and its
            PostDeploy on lab 4.1's prod storage account;
        5.3 gates on the platform resource group, lab 2.1's prod VNet, lab 4.1's platform storage
            account, 5.1's workspace, and on TWO distinct lab-3.2 VMs for Connection Monitor.
      And lab 3.2, after issue #166 caught its load-balancer edge missing:
        3.2 gates on lab 2.1's dev resource group and VNet, and on the dev load balancer that
            2.3 (or 3.1) creates. DependsOn names only 2.3, which reaches 2.1 through its own edge.
      Those phases carry a 'gate:' note, and tests/LabCycle.Tests.ps1 pins every gate edge,
      direct or reached through another phase. Note that 5.1's and 5.3's VM checks are gates in
      this tree - they exit 1 - which is a change from the pre-AVM scripts, where a missing VM
      only warned.

      The same 2026-09-27 sweep read every other Deploy-Bicep.ps1 preflight and found no further
      hard gate. Lab 1.2's check for the lab-1.1 Entra principals is the only one, and it is
      unreachable in the cycle: it runs only under -IncludeRoleAssignments, which the phase does
      not pass.

      DECLARED - follows each lab's stated prerequisites, with no gate read to confirm it.
      Everything else. Reasonable, and re-tested by every live run.

    TIMEOUTS ARE MEASURED NOW, not estimated. The full cycle ran green on the MPN subscription on
    2026-08-30 in 89 minutes wall clock, and these are the per-phase durations it recorded, deploy
    through validate:

        1.2  1.3m    1.3  1.2m    2.1  2.9m    2.2  1.6m
        2.3  2.3m    3.1  1.4m    3.2  2.2m    3.3  6.4m
        3.4  2.7m    4.1  1.8m    4.2  1.2m    4.3  0.8m
        4.4  0.9m    5.1  3.4m    5.2 12.5m    5.3  4.1m

    The limits below are deliberately left far above those numbers rather than trimmed to them. A
    timeout is a backstop against a hung phase, not a performance budget: a run that hits regional
    capacity and retries with backoff legitimately takes several times its measured duration, and a
    limit set at the measured value would turn every slow afternoon into a killed phase. A phase
    killed by one of these is far more likely to mean the lab hung than that the estimate was low -
    which is the opposite of what this note used to say - and it still gets its own status rather
    than being reported as an ordinary failure.

    THE ONE LIMIT THAT WAS ACTUALLY TOO LOW was lab 3.3's TEARDOWN, and it is the reason this note
    is no longer speculative. Measured on 2026-08-30: the Container App deleted immediately and
    then 'Removing Container Apps Environment: dev-skycraft-swc-cae' was still running when the
    20-minute limit killed it - the one teardown failure in an otherwise clean run. Nothing was
    left behind, because the resource group delete that follows swept the environment up anyway,
    but a teardown that reports a failure on every clean run is exactly what teaches an operator to
    discount failures.

    The real duration was then measured in isolation rather than guessed at: lab 3.3 deployed alone
    (7.0 minutes) and torn down alone took 24.3 MINUTES end to end, and completed cleanly - the
    Container Apps Environment is simply slow to delete. Its limit is 45 minutes, which is that
    measurement with the same headroom every other limit here carries.
#>

@{
    Phases = @(

        # -- Module 1 ------------------------------------------------------------------------
        @{
            Id            = '1.1'
            Lab           = 'module-1-identities-governance/1.1-entra-users-groups'
            DeployScript  = 'New-LabUser.ps1'
            Cost          = @{ None = 'Entra users and groups only, the phase deploys no Azure resource' }
            Deploy        = @{}
            PostDeploy    = $null
            Test          = @{}
            DependsOn     = @()
            TimeoutMs     = 900000
            StdinAnswers  = $null
            Excluded      = $null
            OnlyWhenNamed = $true
            # Entra users, guest and groups, no Azure resource and no Bicep. Needs a Microsoft Graph
            # identity (SKYCRAFT_GRAPH_FROM_AZ in the lab-cycle workflow, #527), so it runs only when
            # -Labs names it; a cycle without Graph keeps running from 1.2 as before.
        }
        @{
            Id           = '1.2'
            Lab          = 'module-1-identities-governance/1.2-rbac'
            ParamFile    = 'bicep/parameters/resource-groups.bicepparam'
            Cost         = @{ Amount = 0; Currency = 'EUR'; Per = 'Day'; Source = 'Leaves Behind: daily cost None, an empty resource group costs nothing' }
            Deploy       = @{}
            PostDeploy   = $null
            Test         = @{ SkipRoleAssignments = $true }
            DependsOn    = @()
            TimeoutMs    = 1200000
            StdinAnswers = $null
            Excluded     = $null
            # The three resource groups every later lab deploys into. Root of the graph.
            #
            # Its validator also checks five role assignments for the Entra principals lab 1.1
            # creates. The phase does not create them: it deploys without -IncludeRoleAssignments
            # and the cycle does not run lab 1.1, and this lab's teardown removes the Owner
            # assignment while the resource-group deletes take the other four. Until #254 the
            # validator exited 0 whatever it found, so those checks could fail without anyone seeing;
            # now a failed check is exit 1, and checking them here would report this phase as
            # Failed(Test) on every cycle for objects it never deploys. -SkipRoleAssignments limits
            # the validator to the resource groups, which is all this phase deploys - the role
            # checks still run, and still count, whenever a learner runs Test-Lab.ps1 without it.
        }
        @{
            Id            = '1.2r'
            Lab           = 'module-1-identities-governance/1.2-rbac'
            ParamFile     = 'bicep/parameters/resource-groups.bicepparam'
            Cost          = @{ Amount = 0; Currency = 'EUR'; Per = 'Day'; Source = 'Same template as phase 1.2; role assignments cost nothing' }
            Deploy        = @{ IncludeRoleAssignments = $true }
            PostDeploy    = $null
            Test          = @{}
            DependsOn     = @('1.1', '1.2')
            TimeoutMs     = 1200000
            StdinAnswers  = $null
            Excluded      = $null
            OnlyWhenNamed = $true
            # The five role assignments phase 1.2 leaves out, for the principals phase 1.1 creates,
            # and the full Test-Lab.ps1 with its role checks (#527). Phase 1.2's teardown removes the
            # Owner assignment and the resource-group deletes take the other four.
        }
        @{
            Id           = '1.3'
            Lab          = 'module-1-identities-governance/1.3-governance'
            ParamFile    = 'bicep/parameters/main.bicepparam'
            Cost         = @{ Amount = 0; Currency = 'EUR'; Per = 'Day'; Source = 'Leaves Behind: everything below costs nothing per day' }
            Deploy       = @{}
            PostDeploy   = $null
            Test         = @{}
            DependsOn    = @('1.2')
            TimeoutMs    = 1200000
            StdinAnswers = $null
            Excluded     = $null
            # Locks and subscription-scope policy assignments. Both outlive the resource groups
            # they guard, which is why teardown takes this lab FIRST rather than last: a
            # CanNotDelete lock blocks every delete below it.
        }

        # -- Module 2 ------------------------------------------------------------------------
        @{
            Id           = '2.1'
            Lab          = 'module-2-networking/2.1-virtual-networks'
            ParamFile    = 'bicep/parameters/main.bicepparam'
            Cost         = @{ Amount = 6.42; Currency = 'EUR'; Per = 'Month'; Parts = @(3.21, 3.21); Source = 'Leaves Behind: the two public IPs, about 3.21 EUR each per month' }
            Deploy       = @{}
            PostDeploy   = $null
            Test         = @{}
            DependsOn    = @('1.2')
            TimeoutMs    = 1200000
            StdinAnswers = $null
            Excluded     = $null
        }
        @{
            Id           = '2.2'
            Lab          = 'module-2-networking/2.2-secure-access'
            ParamFile    = 'bicep/parameters/main.bicepparam'
            Cost         = @{ Amount = 0; Currency = 'EUR'; Per = 'Month'; Source = 'Leaves Behind: NSGs, ASGs and service endpoints are free; the optional Bastion (about 122 EUR a month) is left out, Deploy-Bicep.ps1 asks before it deploys it' }
            Deploy       = @{}
            PostDeploy   = $null
            Test         = @{}
            DependsOn    = @('2.1')
            TimeoutMs    = 1200000
            # The empty line answers 'Do you want to deploy Azure Bastion? (y/N)' with the default,
            # which is no. Fed rather than left to end-of-file on purpose: Read-Host on a closed
            # stdin throws under $ErrorActionPreference = 'Stop', and the phase would fail on the
            # prompt rather than on anything to do with the lab.
            StdinAnswers = @('')
            Excluded     = $null
        }
        @{
            Id           = '2.3'
            Lab          = 'module-2-networking/2.3-name-resolution'
            ParamFile    = 'bicep/parameters/main.bicepparam'
            Cost         = @{ Amount = 33.00; Currency = 'EUR'; Per = 'Month'; Source = 'Leaves Behind: reference increment EUR 33.00/month (two DNS zones 0.88, two load balancers 32.12 at the Global reference rate)' }
            Deploy       = @{}
            PostDeploy   = $null
            Test         = @{}
            DependsOn    = @('2.1')
            TimeoutMs    = 1200000
            StdinAnswers = $null
            Excluded     = $null
        }

        # -- Module 3 ------------------------------------------------------------------------
        @{
            Id           = '3.1'
            Lab          = 'module-3-compute/3.1-infrastructure-as-code'
            ParamFile    = 'bicep/parameters/dev.bicepparam'
            Cost         = @{ Amount = 19.27; Currency = 'EUR'; Per = 'Month'; Parts = @(3.21, 16.06); Source = 'Leaves Behind: public IP 3.21 EUR a month plus load balancer 16.06 EUR a month (Global reference)' }
            Deploy       = @{}
            PostDeploy   = $null
            Test         = @{}
            DependsOn    = @('1.2')
            TimeoutMs    = 1800000
            StdinAnswers = $null
            Excluded     = $null
            # Deploys at subscription scope and declares the three resource groups itself, so it
            # does not strictly need 1.2. The edge is declared anyway: without it this phase joins
            # the first ready batch and the run order stops matching the one issue #73 states and
            # the v0.8.0 cycle measured.
            #
            # -Environment defaults to 'dev' on both the deploy script and the validator, so the
            # phase passes neither. prod.bicepparam is in CompileOnly below.
        }
        @{
            Id           = '3.2'
            Lab          = 'module-3-compute/3.2-virtual-machines'
            ParamFile    = 'bicep/parameters/main.bicepparam'
            Cost         = @{ Amount = 2.37; Currency = 'EUR'; Per = 'Day'; Parts = @(1, 1, 0.12, 0.25); Source = 'Leaves Behind: two VMs about 1 EUR each, the auth OS disk about 0.12 EUR, the data disk about 0.25 EUR; the world OS disk has no number there' }
            # -Force skips the deploy confirmation. Before #103 this script read stdin, printed
            # 'Deployment cancelled.' and exited 0, so an unattended chain recorded a success and
            # the VMs were silently never created - which is the failure this whole orchestrator
            # exists to make impossible.
            #
            # -EncryptionStrategy is left at its default, AzureDiskEncryption, so the deploy still
            # creates the Key Vault (7-day soft delete, no purge protection), but -SkipEncryption
            # leaves Enable-Encryption.ps1 unrun (#537, #543): the OS encryption of the auth VM
            # took about 2 hours on Standard_B2s_v2 (2026-10-15) and no later lab needs it (5.2
            # reports an unencrypted auth VM with [INFO], #534). Test-Lab.ps1 reports the missing
            # encryption with [INFO] and does not count it (#534). The teardown passes
            # -IncludeKeyVault, so the vault is purged. To exercise the guide's end state, run
            # Deploy-Bicep.ps1 without -SkipEncryption (about 2 hours; the script waits up to 180
            # minutes) and give the phase a 4 hour limit.
            # 30 minutes: the 2.2-minute measurement below is this unencrypted path.
            # -VmSize Standard_D2als_v6 (2 vCPU, 4 GB, AMD): the test subscription has no cores in the Bsv2 and
            # Basv2 families in Sweden Central (#726), and B v1 and D v3 are not offered there (#615). The v6 sizes
            # cannot use Azure Disk Encryption, which this phase skips anyway. The Cost below is the guide's figure
            # for the default size (the cost check compares it with the guide); Standard_D2als_v6 costs about twice
            # as much (about 1.85 EUR per VM per day).
            Deploy       = @{ Force = $true; SkipEncryption = $true; VmSize = 'Standard_D2als_v6' }
            PostDeploy   = $null
            Test         = @{}
            DependsOn    = @('2.2', '2.3')
            TimeoutMs    = 1800000
            StdinAnswers = $null
            Excluded     = $null
            # Preflight checks the public key only when a selected phase sets this (#415).
            RequiresSshKey = $true
            # gate: verified - exits 1 on a missing $HOME\.ssh\skycraft-dev.pub, dev resource
            # group, dev VNet or dev-skycraft-swc-lb. The load balancer comes from Lab 2.3 or 3.1;
            # the manifest cannot express OR, and 2.3 (which implies 2.1) matches the measured order.
            # gate: verified - in dev it also exits 1 on a missing dev-skycraft-swc-asg-auth or
            # -asg-world, which Lab 2.2 creates (#353).
        }
        @{
            Id           = '3.3'
            Lab          = 'module-3-compute/3.3-containers'
            ParamFile    = 'bicep/parameters/main.bicepparam'
            Cost         = @{ Amount = 2.00; Currency = 'EUR'; Per = 'Day'; Parts = @(0.60, 1.20, 0.20); Source = 'Leaves Behind: registry about 0.60 EUR, container instance about 1.20 EUR, container app up to about 0.20 EUR' }
            Deploy       = @{}
            PostDeploy   = $null
            Test         = @{}
            DependsOn    = @('1.2')
            TimeoutMs    = 1800000
            StdinAnswers = $null
            Excluded     = $null
            # -ResourceGroupName and -Environment both default to dev on the deploy script, the
            # validator and the teardown script, so all three agree without an argument.
        }
        @{
            Id           = '3.4'
            Lab          = 'module-3-compute/3.4-app-service'
            ParamFile    = 'bicep/parameters/main.bicepparam'
            Cost         = @{ Amount = 2.30; Currency = 'USD'; Per = 'Day'; Source = 'Leaves Behind: the P0V4 plan with one instance, about 2.30 USD' }
            Deploy       = @{ PlanSku = 'P0v3' }
            PostDeploy   = $null
            Test         = @{}
            DependsOn    = @('2.1')
            TimeoutMs    = 1200000
            StdinAnswers = $null
            Excluded     = $null
            # Its validator takes resource names rather than an environment, and every default
            # already names the dev resources this phase deploys.
            #
            # -PlanSku P0v3: the test subscription is a Free Trial with no quota for the default
            # P0v4 (SubscriptionIsOverQuotaForSku, #439); the guide and the script name P0v3 as
            # the fallback and Test-Lab.ps1 accepts it. Lab 3.4 passed with it on 2026-11-10.
        }

        # -- Module 4 ------------------------------------------------------------------------
        @{
            Id           = '4.1'
            Lab          = 'module-4-storage/4.1-storage-accounts'
            ParamFile    = 'bicep/parameters/main.bicepparam'
            Cost         = @{ Amount = 0.01; Currency = 'USD'; Per = 'Day'; Source = 'Leaves Behind: all three accounts together well under 0.01 USD per day' }
            # -All, exactly as issue #73 states. Labs 4.4, 5.1 and 5.3 each need a storage account
            # this lab creates in a different environment - prod, platform and platform - so a
            # single-environment deploy here would break three phases below.
            Deploy       = @{ All = $true }
            PostDeploy   = $null
            Test         = @{}
            DependsOn    = @('1.2')
            TimeoutMs    = 1200000
            StdinAnswers = $null
            Excluded     = $null
        }
        @{
            Id           = '4.2'
            Lab          = 'module-4-storage/4.2-blob-storage'
            ParamFile    = 'bicep/parameters/main.bicepparam'
            Cost         = @{ Amount = 0.01; Currency = 'EUR'; Per = 'Day'; Source = 'Leaves Behind: containers 0, the test blobs well under 0.01 EUR' }
            Deploy       = @{}
            PostDeploy   = $null
            Test         = @{}
            DependsOn    = @('4.1')
            TimeoutMs    = 1200000
            StdinAnswers = $null
            Excluded     = $null
            # Its validator checks both the prod and the dev storage account, which is the second
            # reason 4.1 runs with -All.
        }
        @{
            Id           = '4.3'
            Lab          = 'module-4-storage/4.3-azure-files'
            ParamFile    = 'bicep/parameters/main.bicepparam'
            Cost         = @{ Amount = 0.01; Currency = 'USD'; Per = 'Day'; Source = 'Leaves Behind: both shares together well under 0.01 USD per day' }
            Deploy       = @{}
            PostDeploy   = $null
            Test         = @{}
            DependsOn    = @('4.1')
            TimeoutMs    = 1200000
            StdinAnswers = $null
            Excluded     = $null
            # -Environment defaults to 'prod' here, not 'dev'. Deploy, validate and teardown all
            # share that default, so the three agree; it is called out because it is the one lab
            # in module 4 where the default is not dev.
        }
        @{
            Id           = '4.4'
            Lab          = 'module-4-storage/4.4-storage-security'
            ParamFile    = 'bicep/parameters/main.bicepparam'
            Cost         = @{ Amount = 0.01; Currency = 'EUR'; Per = 'Day'; Source = 'Leaves Behind: the dev-assets container well under 0.01 EUR' }
            Deploy       = @{}
            PostDeploy   = $null
            Test         = @{}
            DependsOn    = @('2.2', '4.1')
            TimeoutMs    = 1200000
            StdinAnswers = $null
            Excluded     = $null
            # Puts the prod storage account behind a firewall that admits WorldSubnet, which only
            # carries the Microsoft.Storage service endpoint after lab 2.2 - hence the edge to 2.2
            # rather than to 2.1. -Environment defaults to 'prod' and its ValidateSet is dev|prod,
            # so there is no platform variant to get wrong any more.
        }

        # -- Module 5 ------------------------------------------------------------------------
        @{
            Id         = '5.1'
            Lab        = 'module-5-monitoring-maintenance/5.1-azure-monitor'
            ParamFile  = 'bicep/parameters/main.bicepparam'
            Cost         = @{ None = 'The guide lists no price: the workspace bills for the data it ingests' }
            # OpsEmail is filled in by the orchestrator from its own -OpsEmail parameter. It is
            # mandatory on this script, so leaving it out makes the phase hang on a prompt.
            Deploy     = @{ Force = $true }
            PostDeploy = $null
            Test       = @{}
            DependsOn  = @('3.2', '4.1')
            # 150 min: Test-Lab waits up to 90 minutes from the agent install (AgentInstallWaitMinutes), or
            # 45 for a new workspace's Heartbeat table plus 10 for a row where the install time is unreadable
            # (55 in all, #369), on top of the deploy. A manifest test pins the limit above the validator's defaults.
            TimeoutMs  = 9000000
            StdinAnswers = $null
            Excluded   = $null
            # gate: verified - exits 1 on a missing platform resource group, on finding no lab-3.2
            # VM in either dev or prod, and on an empty platform resource group.
            RequiresOpsEmail = $true
        }
        @{
            Id           = '5.2'
            Lab          = 'module-5-monitoring-maintenance/5.2-business-continuity'
            ParamFile    = 'bicep/parameters/main.bicepparam'
            Cost         = @{ None = 'The guide lists no price for the vault backups or the Site Recovery replication' }
            # -SkipSiteRecovery on the deploy and the validator (#543): the deploy would otherwise
            # wait for Site Recovery's initial replication of the world VM (about 45 minutes live on
            # 2026-10-17, #366), and no later lab needs it. The validator prints its three
            # replication checks as [SKIP] and does not count them; the cycle report lists them
            # under Not run.
            Deploy       = @{ Force = $true; SkipSiteRecovery = $true }
            # Its validator asserts a blob backup instance that the Bicep does not create, so the
            # phase runs New-LabBlobBackup.ps1 between deploy and validate. Without it the lab
            # deploys correctly and then fails its own check.
            PostDeploy   = @{ Script = 'New-LabBlobBackup.ps1'; Arguments = @{} }
            Test         = @{ SkipSiteRecovery = $true }
            DependsOn    = @('4.1', '5.1')
            # 45 minutes: 12.5 minutes measured without the replication wait, with the same
            # headroom as the other limits. Drop -SkipSiteRecovery and give it 90 minutes to
            # exercise Step 5.2.6.
            TimeoutMs    = 2700000
            StdinAnswers = $null
            Excluded     = $null
            # gate: verified - exits 1 on a missing platform resource group, a missing 5.1
            # workspace or a missing 5.1 action group (skycraft-ops-ag); its PostDeploy
            # New-LabBlobBackup.ps1 creates SkyCraft-Blob-Policy and exits 1 on a missing 4.1
            # prodskycraftswcsa (needs 4.1 -All). Its VM and key vault checks only warn.
            #
            # Without -SkipSiteRecovery the deploy also runs Enable-SiteRecovery.ps1 for the
            # unencrypted world VM (replication to North Europe, Test-Lab checks it Protected); the
            # teardown disables replication when there is one and handles none.
            #
            # With Lab 3.2 run -SkipEncryption the auth VM is plain: the deploy still finds the 3.2
            # vault (the Bicep creates it either way) and grants Backup Management Service Key Vault
            # Administrator on it before it enables backup (#368), and Test-Lab reports the missing
            # encryption with [INFO] (#534).
            # Finding that app needs a Microsoft Graph token in the Az sign-in (#397).
            #
            # This is the lab that creates the Recovery Services Vault. See Remove-LabCycle.ps1 and
            # TROUBLESHOOTING.md for why its teardown needs a minimum az CLI / Az PowerShell.
        }
        @{
            Id           = '5.3'
            Lab          = 'module-5-monitoring-maintenance/5.3-network-monitoring'
            ParamFile    = 'bicep/parameters/main.bicepparam'
            Cost         = @{ None = 'The guide lists no price for the connection monitor or the flow log' }
            Deploy       = @{ Force = $true }
            PostDeploy   = $null
            Test         = @{}
            DependsOn    = @('2.1', '3.2', '4.1', '5.1')
            TimeoutMs    = 1800000
            StdinAnswers = $null
            Excluded     = $null
            # gate: verified - exits 1 on a missing platform resource group, a missing prod VNet, a
            # missing platform storage account, a missing 5.1 workspace, or fewer than two distinct
            # lab-3.2 VMs. The two-VM requirement is Connection Monitor's, and it is why the edge
            # to 3.2 is a gate here rather than a preference.
            #
            # Deploys into NetworkWatcherRG, a resource group Azure owns and this repository must
            # not delete. Remove-LabCycle.ps1 removes this lab's children from it and leaves the
            # group standing.
        }
    )

    # -- Parameter files this cycle compiles but never deploys ---------------------------------
    # Recorded rather than omitted. The manifest accounting test requires every .bicepparam in the
    # repository to appear exactly once across Phases and CompileOnly, so a file that quietly stops
    # being deployed cannot also quietly stop being counted.
    # Tokens the session must be able to obtain. PhaseIds always need it; CleanupPhaseIds only
    # when the run tears down (phase 1.2 deploys no role assignment, so only its teardown calls
    # Graph); EnvPhaseIds only when the environment variable EnvVar is set (phase 1.1 takes its
    # Graph token from the Az sign-in in that mode and signs in on its own otherwise).
    TokenRequirements = @(
        @{
            Name = 'Microsoft Graph'; ResourceTypeName = 'MSGraph'
            PhaseIds = @('1.2r', '5.2'); CleanupPhaseIds = @('1.2')
            EnvVar = 'SKYCRAFT_GRAPH_FROM_AZ'; EnvPhaseIds = @('1.1')
        }
        @{ Name = 'Log Analytics'; ResourceTypeName = 'OperationalInsights'; PhaseIds = @('5.1') }
    )

    CompileOnly = @(
        @{
            Lab       = 'module-3-compute/3.1-infrastructure-as-code'
            ParamFile = 'bicep/parameters/prod.bicepparam'
            Reason    = "Lab 3.1's deploy script takes one -Environment per invocation and the cycle runs one phase per lab, so only dev.bicepparam is deployed. Deploying prod here would add nothing the cycle does not already have: 3.1's prod parameters declare the same prod resource group and 10.2.0.0/16 VNet that lab 2.1 already creates and that lab 2.1's validator already checks. The file is still compiled by the repository's parameter-file tests, so a syntax or schema break in it still fails CI."
        }
    )

    # -- Checks this cycle does not run ---------------------------------------------------------
    # Listed in the report's Not run section and the final console summary (#543), so a green
    # cycle is not read as covering them. A 'Phase' ties an entry to a phase: it is listed only
    # when that phase ran. An entry without one is always listed.
    NotRun = @(
        @{ Name = 'Lab 1.1 (Entra users and groups)'; Reason = 'not a phase: the cycle starts at lab 1.2 and never creates or validates lab 1.1 objects' }
        @{ Name = 'Lab 1.2 role assignment checks'; Phase = '1.2'; Reason = 'Test-Lab.ps1 runs with -SkipRoleAssignments: the phase deploys no role assignments' }
        @{ Name = 'Lab 3.2 Azure Disk Encryption of the auth VM'; Phase = '3.2'; Reason = 'deployed with -SkipEncryption (about 2 hours); Test-Lab.ps1 reports it as [INFO]' }
        @{ Name = 'Lab 5.2 Site Recovery replication checks (item present, Protected, health Normal)'; Phase = '5.2'; Reason = 'deployed and validated with -SkipSiteRecovery (about 45 minutes of replication)' }
    )

    # -- Soft-delete guards ---------------------------------------------------------------------
    # Names this run needs that a PREVIOUS run can still be holding. Key Vaults, Log Analytics
    # workspaces and Recovery Services Vaults are not deleted immediately - the name stays
    # reserved - so a teardown that looked clean can block the next deployment, in the Key Vault
    # case for up to 90 days when purge protection is on.
    #
    # Preflight reports these and stops. It never purges: purging is irreversible, and an
    # unattended orchestrator should not be the thing that makes that call.
    #
    # 'Needle' is what the manifest test greps for in the lab's own files. It is a stem rather than
    # the full name because lab 3.2 builds its vault name at run time as
    # "$Environment-skycraft-swc-kv", so the whole name appears nowhere in the source.
    #
    # ON LAB 3.2's KEY VAULT: the 3.2 phase deploys with -EncryptionStrategy at its default,
    # AzureDiskEncryption, and -SkipEncryption, so this cycle still creates the vault (the disk
    # encryption is what is skipped), and its teardown passes -IncludeKeyVault, which deletes and
    # purges it. A teardown that could not purge it (or kept it because an encrypted auth VM is
    # still there) leaves the name taken, which is what this guard catches.
    SoftDeleteGuards = @(
        @{ Kind = 'KeyVault';              Name = 'dev-skycraft-swc-kv';       Needle = 'skycraft-swc-kv';  ResourceGroup = 'dev-skycraft-swc-rg';      Lab = 'module-3-compute/3.2-virtual-machines' }
        @{ Kind = 'KeyVault';              Name = 'prod-skycraft-swc-kv';      Needle = 'skycraft-swc-kv';  ResourceGroup = 'prod-skycraft-swc-rg';     Lab = 'module-3-compute/3.2-virtual-machines' }
        @{ Kind = 'LogAnalytics';          Name = 'platform-skycraft-swc-law'; Needle = 'skycraft-swc-law'; ResourceGroup = 'platform-skycraft-swc-rg'; Lab = 'module-5-monitoring-maintenance/5.1-azure-monitor' }
        @{ Kind = 'RecoveryServicesVault'; Name = 'platform-skycraft-swc-rsv'; Needle = 'skycraft-swc-rsv'; ResourceGroup = 'platform-skycraft-swc-rg'; Lab = 'module-5-monitoring-maintenance/5.2-business-continuity' }
    )

    # -- Unique names ---------------------------------------------------------------------------
    # Names unique across Azure that a lab script takes as a parameter (#438). The defaults were
    # taken outside the test subscription on 2026-10-27, so a run there passes its own through
    # Invoke-LabCycle.ps1 -UniqueNames. The value goes to the lab's Deploy, Test and teardown
    # invocations, and replaces Default in the soft-delete guard that names it. The cycle deploys
    # dev only, so each lab listed here has one teardown invocation (a manifest test pins that).
    #
    # Parameter is the key the operator passes. Two optional fields cover the labs that do not take
    # it under that name or in every script:
    #   ScriptParameter  the scripts' own name for it. Labs 4.3 and 4.4 take one -StorageAccountName
    #                    for whichever environment they target, and the cycle runs them on prod.
    #   Steps            the scripts that take it (Deploy, PostDeploy, Test, Remove); the default is
    #                    Deploy, Test and Remove. Lab 5.2 creates no account and 5.3 only reads one.
    #
    # The three storage accounts are created by Lab 4.1 and used by the rest of Modules 4 and 5, so
    # PlatformSaName, DevSaName and ProdSaName each appear on every lab that uses the account. Lab
    # 5.1 finds the platform account as the only storage account in the platform resource group and
    # needs no name.
    UniqueNames = @(
        @{ Parameter = 'KeyVaultName';   Lab = 'module-3-compute/3.2-virtual-machines'; Default = 'dev-skycraft-swc-kv' }
        @{ Parameter = 'AcrName';        Lab = 'module-3-compute/3.3-containers';       Default = 'devskycraftswcacr01' }
        @{ Parameter = 'AppName';        Lab = 'module-3-compute/3.4-app-service';      Default = 'dev-skycraft-swc-app01' }
        @{ Parameter = 'PlatformSaName'; Lab = 'module-4-storage/4.1-storage-accounts'; Default = 'platformskycraftswcsa' }
        @{ Parameter = 'DevSaName';      Lab = 'module-4-storage/4.1-storage-accounts'; Default = 'devskycraftswcsa' }
        @{ Parameter = 'ProdSaName';     Lab = 'module-4-storage/4.1-storage-accounts'; Default = 'prodskycraftswcsa' }
        @{ Parameter = 'DevSaName';      Lab = 'module-4-storage/4.2-blob-storage';     Default = 'devskycraftswcsa' }
        @{ Parameter = 'ProdSaName';     Lab = 'module-4-storage/4.2-blob-storage';     Default = 'prodskycraftswcsa' }
        @{ Parameter = 'ProdSaName';     Lab = 'module-4-storage/4.3-azure-files';      Default = 'prodskycraftswcsa'; ScriptParameter = 'StorageAccountName' }
        @{ Parameter = 'ProdSaName';     Lab = 'module-4-storage/4.4-storage-security'; Default = 'prodskycraftswcsa'; ScriptParameter = 'StorageAccountName' }
        @{ Parameter = 'ProdSaName';     Lab = 'module-5-monitoring-maintenance/5.2-business-continuity'; Default = 'prodskycraftswcsa'; Steps = @('PostDeploy', 'Test', 'Remove') }
        @{ Parameter = 'PlatformSaName'; Lab = 'module-5-monitoring-maintenance/5.3-network-monitoring'; Default = 'platformskycraftswcsa'; Steps = @('Deploy') }
        @{ Parameter = 'KeyVaultName';   Lab = 'module-5-monitoring-maintenance/5.2-business-continuity'; Default = 'dev-skycraft-swc-kv' }
    )

    # -- Teardown -------------------------------------------------------------------------------
    # ONE ENTRY PER LAB, and the order here is the order Remove-LabCycle.ps1 runs them in. It is
    # NOT simply the reverse of the deploy order: lab 1.3 is hoisted to the front because it owns
    # the CanNotDelete locks, and a lock left in place blocks every delete below it.
    #
    # After 1.3, the remainder IS reverse deploy order, for the reason the deploy order existed:
    # a lab is removed only once everything that depended on it is gone.
    #
    # INVOCATIONS, and why an entry holds a list rather than one argument set. Measured against
    # this tree: labs 3.1 and 4.1 offer -Environment 'all' and take one call; lab 3.2 allows only
    # dev|prod and lab 4.3 and 4.4 only their own two or three, with no 'all' anywhere. A single
    # call for those would delete one environment and silently leave the rest standing, which the
    # report would record as a completed teardown. So a lab lists one invocation per call it
    # actually needs, and the calls differ in their arguments, so none repeats another's work.
    #
    # Only the environments this cycle actually deployed are torn down. Lab 4.4 deploys prod only,
    # so its teardown is prod only; asking it to remove a dev deployment that was never made turns
    # a clean teardown into a reported failure.
    Teardowns = @(
        @{ Lab = 'module-1-identities-governance/1.3-governance';           Invocations = @(@{ Force = $true }); TimeoutMs = 1200000 }
        @{ Lab = 'module-5-monitoring-maintenance/5.3-network-monitoring';  Invocations = @(@{ Force = $true }); TimeoutMs = 1800000 }
        @{ Lab = 'module-5-monitoring-maintenance/5.2-business-continuity'; Invocations = @(@{ Force = $true }); TimeoutMs = 1800000 }
        @{ Lab = 'module-5-monitoring-maintenance/5.1-azure-monitor';       Invocations = @(@{ Force = $true }); TimeoutMs = 1200000
           LeavesBehind = @(@{ What = "the name 'platform-skycraft-swc-law'"; Why = 'the workspace is deleted into a 14-day soft-delete window that keeps the name reserved. Not a failure and not a cost: Azure recovers the workspace when the same name is redeployed to the same resource group, which preflight reports as a warning rather than a stop.' }) }
        @{ Lab = 'module-4-storage/4.4-storage-security';                   Invocations = @(@{ Environment = 'prod'; Force = $true }); TimeoutMs = 1200000 }
        @{ Lab = 'module-4-storage/4.3-azure-files';                        Invocations = @(@{ Environment = 'prod'; Force = $true }); TimeoutMs = 1200000 }
        @{ Lab = 'module-4-storage/4.2-blob-storage';                       Invocations = @(@{ Force = $true }); TimeoutMs = 1200000 }
        @{ Lab = 'module-4-storage/4.1-storage-accounts';                   Invocations = @(@{ Environment = 'all'; Force = $true }); TimeoutMs = 1200000 }
        @{ Lab = 'module-3-compute/3.4-app-service';                        Invocations = @(@{ Force = $true }); TimeoutMs = 1200000 }
        # 45 minutes, and the one limit in this file set from a measurement rather than from
        # caution. Measured 2026-08-30: this teardown takes 24.3 minutes, all of it the Container
        # Apps Environment, and the previous 20-minute limit killed it mid-delete. See the TIMEOUTS
        # note at the top.
        @{ Lab = 'module-3-compute/3.3-containers';                         Invocations = @(@{ Force = $true }); TimeoutMs = 2700000 }
        @{ Lab = 'module-3-compute/3.2-virtual-machines';                   Invocations = @(@{ Environment = 'dev'; Force = $true; IncludeKeyVault = $true }); TimeoutMs = 1800000 }
        @{ Lab = 'module-3-compute/3.1-infrastructure-as-code';             Invocations = @(@{ Environment = 'all'; Force = $true }); TimeoutMs = 1200000 }
        @{ Lab = 'module-2-networking/2.3-name-resolution';                 Invocations = @(@{ Force = $true }); TimeoutMs = 1200000 }
        @{ Lab = 'module-2-networking/2.2-secure-access';                   Invocations = @(@{ Force = $true }); TimeoutMs = 1200000 }
        @{ Lab = 'module-2-networking/2.1-virtual-networks';                Invocations = @(@{ Force = $true }); TimeoutMs = 1200000 }
        @{ Lab = 'module-1-identities-governance/1.2-rbac';                 Invocations = @(@{ Force = $true }); TimeoutMs = 1200000 }
        # Last: Lab 1.2's role assignments name these principals. Only when -Labs names phase 1.1 (#527).
        @{ Lab = 'module-1-identities-governance/1.1-entra-users-groups';   Invocations = @(@{ Force = $true }); TimeoutMs = 900000; OnlyWhenNamed = $true }
    )

    # -- What the cycle checks and deletes after every lab has been torn down ----------------------
    # Run by Remove-LabCycle.ps1 once each lab has been through its own Remove-LabResource.ps1.
    #
    # ON AzureBackupRG_<region>_<n>, AND A CORRECTION. Issue #73 said this leftover was unowned and
    # allowed collecting it here. That is no longer true: #111 gave lab 5.2's Remove-LabResource.ps1
    # exactly that job, for issue #105, and it does it better than a sweep here could. THE GROUP IS
    # SHARED - it can hold restore point collections for protected VMs that have nothing to do with
    # SkyCraft - so lab 5.2 removes only collections named 'AzureBackup_*skycraft*' and deletes the
    # group only if that leaves it empty.
    #
    # So the prefix below drives an ASSERTION, not a delete. What must be gone is SkyCraft's
    # contribution to that group, not the group.
    #
    # NetworkWatcherRG is Azure's own resource group and is NEVER deleted - only lab 5.3's children
    # inside it. Deleting the group would take out Network Watcher for every other workload in the
    # subscription.
    ResidualSweep = @{
        # Retained IDs let teardown detect diagnostics whose parent disappeared in an earlier run.
        DiagnosticResources = @(
            @{ ResourceGroup = 'dev-skycraft-swc-rg'; ResourceType = 'Microsoft.KeyVault/vaults'; Name = 'dev-skycraft-swc-kv'; NameParameter = 'KeyVaultName' }
            @{ ResourceGroup = 'prod-skycraft-swc-rg'; ResourceType = 'Microsoft.KeyVault/vaults'; Name = 'prod-skycraft-swc-kv' }
            @{ ResourceGroup = 'platform-skycraft-swc-rg'; ResourceType = 'Microsoft.RecoveryServices/vaults'; Name = 'platform-skycraft-swc-rsv' }
            @{ ResourceGroup = 'platform-skycraft-swc-rg'; ResourceType = 'Microsoft.DataProtection/backupVaults'; Name = 'platform-skycraft-swc-bv' }
            @{ ResourceGroup = 'platform-skycraft-swc-rg'; ResourceType = 'Microsoft.Storage/storageAccounts'; Name = 'platformskycraftswcsa'; NameParameter = 'PlatformSaName' }
            @{ ResourceGroup = 'dev-skycraft-swc-rg'; ResourceType = 'Microsoft.Storage/storageAccounts'; Name = 'devskycraftswcsa'; NameParameter = 'DevSaName' }
            @{ ResourceGroup = 'prod-skycraft-swc-rg'; ResourceType = 'Microsoft.Storage/storageAccounts'; Name = 'prodskycraftswcsa'; NameParameter = 'ProdSaName' }
        )

        # Matched as a prefix against resource group names. Used only to find SkyCraft-owned restore
        # point collections still parked in one, which is a failure: lab 5.2's teardown should have
        # removed them.
        BackupResourceGroupPrefix = 'AzureBackupRG_'

        # Vaults that must be gone once teardown has run. Issue #73 is explicit that a surviving
        # vault is a failure, not expected residue, so these are asserted rather than reported.
        AssertAbsent = @(
            @{ Kind = 'RecoveryServicesVault'; Name = 'platform-skycraft-swc-rsv'; ResourceGroup = 'platform-skycraft-swc-rg' }
            @{ Kind = 'DataProtectionBackupVault'; Name = 'platform-skycraft-swc-bv'; ResourceGroup = 'platform-skycraft-swc-rg' }
        )

        # Subscription-scope budgets that must be gone once teardown has run (#526). Lab is the lab
        # of origin. KeptByDesign, when present, is the reason the budget is kept: it is reported
        # as kept and does not fail. The budget at resource group scope is deleted with its group,
        # which ResourceGroups below already asserts.
        AssertAbsentBudgets = @(
            @{ Name = 'SkyCraft-Monthly-Budget'; Lab = '1.3' }
        )

        # Lab 1.3's policy assignments at subscription scope that must be gone once teardown has
        # run (#526, decision D19: policy assignments only, no role assignments or locks). Name is
        # the Name of a spec in Lab 1.3's scripts/LabPolicyAssignment.ps1, which matches an
        # assignment by its definition and its resource or display name. KeptByDesign as above.
        AssertAbsentPolicyAssignments = @(
            @{ Name = 'Require-Environment-Tag-RG'; Lab = '1.3' }
            @{ Name = 'Enforce-Project-Tag'; Lab = '1.3' }
            @{ Name = 'Inherit-Project-Tag'; Lab = '1.3' }
            @{ Name = 'Restrict-Azure-Regions'; Lab = '1.3' }
        )

        # Deleted last, after every lab teardown has run against them. Emptied by the per-lab
        # scripts; removed here so the subscription is left as the cycle found it.
        #
        # platform-skycraft-swc-rpc1-rg is lab 5.2's instant-restore snapshot group (#184). Lab
        # 5.2's own teardown deletes it, so here it is normally "already gone"; listing it makes a
        # surviving one an assertion failure rather than a silent leftover. Unlike AzureBackupRG_*
        # it is SkyCraft's alone - the VM backup policy names it and nothing else writes to it.
        ResourceGroups = @(
            'dev-skycraft-swc-rg'
            'prod-skycraft-swc-rg'
            'platform-skycraft-swc-rg'
            'platform-skycraft-swc-rpc1-rg'
        )
    }

    # -- Tooling floor ----------------------------------------------------------------------------
    # Asserted by Remove-LabCycle.ps1 before it touches anything, and the reason is specific rather
    # than general hygiene. Azure Backup lets you delete a Recovery Services Vault that holds only
    # SOFT-DELETED items; the vault then enters a soft-deleted state itself, at no cost, and stops
    # being an active ARM resource. Older tooling does not use that path: it insists on a fully
    # empty vault, which cannot happen while soft delete is on, and the operator is left waiting
    # out the 14-day window. That is almost certainly the origin of the 'permanent RSV residual'
    # this repository believed in until PR #102 disproved it.
    #
    # Failing fast here, with this message, is much better than letting the delete fail deep in a
    # teardown that has already removed fifteen other labs.
    ToolingFloor = @{
        AzCli        = '2.75.0'
        AzPowerShell = '7.5.0'
    }
}
