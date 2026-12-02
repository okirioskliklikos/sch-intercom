# School Intercom: έλεγχοι του εγκαταστάτη πριν από την αντιγραφή αρχείων (Δ, 2/12/2026).
#
# Ο εγκαταστάτης δεν έχει ακόμη Python· αυτό το script (PowerShell 5.1, .NET 4.7.2+) κάνει:
#
#   -Action find  [-ManagerHost IP]  Βήμα 1: βρίσκει τον Manager (UDP ερώτηση στη 50556,
#                                    όπως ο Client) ή ελέγχει ότι απαντά η IP που δόθηκε.
#                                    Μετρά μόνο όποιος έχει ανοιχτή τη θύρα εγγραφής 50559
#                                    (δηλαδή Κύριος που εξυπηρετεί).
#   -Action check -ManagerHost IP -Code XXXX-XXXX-XXXX
#                                    Βήμα 2: ελέγχει τον κωδικό εγκατάστασης με το ίδιο
#                                    πρωτόκολλο με τον Client (shared/install_code.py): ο
#                                    Manager αποδεικνύει πρώτος ότι ξέρει τον κωδικό, δεμένα
#                                    με το πιστοποιητικό TLS του· ο κωδικός δεν ταξιδεύει.
#
# Αποτέλεσμα: κωδικός εξόδου και (με -Out) αρχείο ASCII με γραμμές key=value
# (status, host, fingerprint). Τα μηνύματα προς τον χρήστη είναι στο .iss.
#   0 ok · 1 δεν βρέθηκε / δεν απαντά · 2 λάθος κωδικός · 3 πολλές λάθος προσπάθειες
#   4 πολλοί Manager · 5 άλλο σφάλμα
param(
    [ValidateSet("find", "check")][string]$Action = "find",
    [string]$ManagerHost = "",
    [string]$Code = "",
    [string]$Out = "",
    [int]$Port = 50559,
    [int]$DiscoveryPort = 50556,
    [double]$Seconds = 2.5
)

$ErrorActionPreference = "Stop"
Set-StrictMode -Version 2

$Alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
$Protocol = 3
$NonceBytes = 32
$NetworkTimeoutMs = 8000
$ServerName = "school-intercom-director"

function Write-Result([int]$Exit, [string]$Status, [hashtable]$Values = @{}) {
    if ($Out) {
        $lines = @("status=$Status")
        foreach ($key in $Values.Keys) { $lines += "$key=$($Values[$key])" }
        [IO.File]::WriteAllLines($Out, [string[]]$lines, (New-Object Text.ASCIIEncoding))
    }
    Write-Output "status=$Status"
    foreach ($key in $Values.Keys) { Write-Output "$key=$($Values[$key])" }
    exit $Exit
}

function Test-Port([string]$Address, [int]$TcpPort, [int]$TimeoutMs = 2500) {
    $client = New-Object Net.Sockets.TcpClient
    try {
        $task = $client.ConnectAsync($Address, $TcpPort)
        return ($task.Wait($TimeoutMs) -and $client.Connected)
    } catch {
        return $false
    } finally {
        $client.Close()
    }
}

# ------------------------------------------------------------------ Βήμα 1: εντοπισμός
function Get-BroadcastTargets {
    $targets = @("255.255.255.255")
    try {
        foreach ($nic in [Net.NetworkInformation.NetworkInterface]::GetAllNetworkInterfaces()) {
            if ($nic.OperationalStatus -ne "Up") { continue }
            foreach ($unicast in $nic.GetIPProperties().UnicastAddresses) {
                if ($unicast.Address.AddressFamily -ne "InterNetwork" -or -not $unicast.IPv4Mask) { continue }
                $ip = $unicast.Address.GetAddressBytes()
                $mask = $unicast.IPv4Mask.GetAddressBytes()
                if ($ip[0] -eq 127) { continue }
                $broadcast = New-Object byte[] 4
                for ($i = 0; $i -lt 4; $i++) { $broadcast[$i] = $ip[$i] -bor (255 - $mask[$i]) }
                $targets += ([Net.IPAddress]$broadcast).ToString()
            }
        }
    } catch { }
    return $targets | Select-Object -Unique
}

function Get-LocalAddresses {
    $addresses = @{ "127.0.0.1" = $true }
    try {
        foreach ($nic in [Net.NetworkInformation.NetworkInterface]::GetAllNetworkInterfaces()) {
            foreach ($unicast in $nic.GetIPProperties().UnicastAddresses) {
                $addresses[$unicast.Address.ToString()] = $true
            }
        }
    } catch { }
    return $addresses
}

function Find-Managers {
    # Ίδια ερώτηση με τον Client: "SIDQ2:" συμπληρωμένο με κενά ως 128 bytes.
    $query = [Text.Encoding]::ASCII.GetBytes("SIDQ2:".PadRight(128))
    $magic = "SID2:"
    $local = Get-LocalAddresses
    $targets = Get-BroadcastTargets
    $udp = New-Object Net.Sockets.UdpClient 0
    $udp.EnableBroadcast = $true
    $udp.Client.ReceiveTimeout = 200
    $found = @{}
    $deadline = [DateTime]::UtcNow.AddSeconds($Seconds)
    $nextAsk = [DateTime]::MinValue
    try {
        while ([DateTime]::UtcNow -lt $deadline) {
            if ([DateTime]::UtcNow -ge $nextAsk) {
                foreach ($target in $targets + @("127.0.0.1")) {
                    try { [void]$udp.Send($query, $query.Length, $target, $DiscoveryPort) } catch { }
                }
                $nextAsk = [DateTime]::UtcNow.AddMilliseconds(500)
            }
            $sender = New-Object Net.IPEndPoint ([Net.IPAddress]::Any), 0
            try {
                $packet = $udp.Receive([ref]$sender)
            } catch {
                continue    # timeout ή πακέτο μεγαλύτερο από το buffer (Windows)
            }
            if ($packet.Length -gt 512) { continue }
            $text = [Text.Encoding]::ASCII.GetString($packet)
            if (-not $text.StartsWith($magic)) { continue }
            try {
                $beacon = $text.Substring($magic.Length) | ConvertFrom-Json
                $id = [string]$beacon.id
                [void][Guid]::Parse($id)
            } catch {
                continue
            }
            $address = $sender.Address.ToString()
            if ($local.ContainsKey($address)) { $address = "127.0.0.1" }
            $found["$address|$id"] = @{ host = $address; id = $id }
        }
    } finally {
        $udp.Close()
    }
    # Μόνο όσοι έχουν ανοιχτή τη θύρα εγγραφής (Κύριος που εξυπηρετεί)· έως 8, όπως ο Client.
    $open = @{}
    foreach ($item in ($found.Values | Select-Object -First 8)) {
        if (-not $open.ContainsKey($item.host) -and (Test-Port $item.host $Port)) {
            $open[$item.host] = $item.id
        }
    }
    return $open
}

# ------------------------------------------------------------------ Βήμα 2: κωδικός
function Get-NormalizedCode([string]$Text) {
    $value = ($Text.ToUpperInvariant() -replace "[\s-]", "")
    if ($value.Length -ne 12) { return $null }
    foreach ($ch in $value.ToCharArray()) {
        if ($Alphabet.IndexOf($ch) -lt 0) { return $null }
    }
    return $value
}

function Join-Bytes([byte[][]]$Parts) {
    $stream = New-Object IO.MemoryStream
    foreach ($part in $Parts) { $stream.Write($part, 0, $part.Length) }
    return , $stream.ToArray()
}

function Get-Mac([byte[]]$Key, [string]$Label, [byte[][]]$Parts) {
    $hmac = New-Object Security.Cryptography.HMACSHA256 (, $Key)
    try {
        $data = Join-Bytes (@(, [Text.Encoding]::ASCII.GetBytes($Label)) + $Parts)
        return , $hmac.ComputeHash($data)
    } finally {
        $hmac.Dispose()
    }
}

function Test-Equal([byte[]]$A, [byte[]]$B) {
    if ($A.Length -ne $B.Length) { return $false }
    $diff = 0
    for ($i = 0; $i -lt $A.Length; $i++) { $diff = $diff -bor ($A[$i] -bxor $B[$i]) }
    return $diff -eq 0
}

function Read-Exact($Stream, [int]$Size) {
    $buffer = New-Object byte[] $Size
    $offset = 0
    while ($offset -lt $Size) {
        $read = $Stream.Read($buffer, $offset, $Size - $offset)
        if ($read -le 0) { throw "closed" }
        $offset += $read
    }
    return , $buffer
}

function Read-Message($Stream) {
    $head = Read-Exact $Stream 4
    $length = ([int]$head[0] -shl 24) -bor ([int]$head[1] -shl 16) -bor ([int]$head[2] -shl 8) -bor [int]$head[3]
    if ($length -lt 1 -or $length -gt 8192) { throw "length" }
    $body = Read-Exact $Stream $length
    return [Text.Encoding]::UTF8.GetString($body) | ConvertFrom-Json
}

function Send-Message($Stream, [hashtable]$Message) {
    $body = [Text.Encoding]::UTF8.GetBytes(($Message | ConvertTo-Json -Compress))
    $length = $body.Length
    $head = [byte[]]@((($length -shr 24) -band 255), (($length -shr 16) -band 255),
                      (($length -shr 8) -band 255), ($length -band 255))
    $Stream.Write($head, 0, 4)
    $Stream.Write($body, 0, $body.Length)
    $Stream.Flush()
}

function Test-InstallCode([string]$Address, [string]$Value) {
    $client = New-Object Net.Sockets.TcpClient
    $task = $client.ConnectAsync($Address, $Port)
    if (-not $task.Wait(3000) -or -not $client.Connected) {
        $client.Close()
        Write-Result 1 "noanswer" @{ host = $Address }
    }
    $client.ReceiveTimeout = $NetworkTimeoutMs
    $client.SendTimeout = $NetworkTimeoutMs
    # Το πιστοποιητικό δεν επαληθεύεται εδώ· το κάνει η απόδειξη του Manager, που είναι
    # δεμένη με το αποτύπωμα του πιστοποιητικού αυτής της σύνδεσης.
    $accept = [Net.Security.RemoteCertificateValidationCallback] { param($s, $c, $ch, $e) $true }
    $ssl = New-Object Net.Security.SslStream ($client.GetStream(), $false, $accept)
    try {
        # TLS 1.2 (το ελάχιστο του Manager): υπάρχει σε όλα τα Windows 10/11.
        $ssl.AuthenticateAsClient($ServerName, $null,
            [Security.Authentication.SslProtocols]::Tls12, $false)
        $raw = $ssl.RemoteCertificate.GetRawCertData()
        $sha = [Security.Cryptography.SHA256]::Create()
        $certFp = $sha.ComputeHash($raw)
        $rng = New-Object Security.Cryptography.RNGCryptoServiceProvider
        $clientNonce = New-Object byte[] $NonceBytes
        $rng.GetBytes($clientNonce)
        Send-Message $ssl @{ type = "hello"; version = $Protocol;
                             client_nonce = [Convert]::ToBase64String($clientNonce) }
        $reply = Read-Message $ssl
        if ($reply.type -eq "rejected") {
            if ($reply.reason -eq "busy") { Write-Result 3 "busy" @{ host = $Address } }
            Write-Result 5 "error" @{ host = $Address; reason = [string]$reply.reason }
        }
        if ($reply.type -ne "manager") { Write-Result 5 "error" @{ host = $Address; reason = "reply" } }
        $salt = [Convert]::FromBase64String($reply.salt)
        $iterations = [int]$reply.iterations
        $managerNonce = [Convert]::FromBase64String($reply.manager_nonce)
        if ($iterations -lt 10000 -or $iterations -gt 10000000 -or $salt.Length -lt 8 -or
                $managerNonce.Length -ne $NonceBytes) {
            Write-Result 5 "error" @{ host = $Address; reason = "parameters" }
        }
        $derive = New-Object Security.Cryptography.Rfc2898DeriveBytes (
            [Text.Encoding]::ASCII.GetBytes($Value), $salt, $iterations,
            [Security.Cryptography.HashAlgorithmName]::SHA256)
        $key = $derive.GetBytes(32)
        $parts = [byte[][]]@($certFp, $clientNonce, $managerNonce)
        $expected = Get-Mac $key "SICM-manager" $parts
        if (-not (Test-Equal $expected ([Convert]::FromBase64String($reply.proof)))) {
            # Λάθος κωδικός ή ψεύτικος Manager: δεν στέλνουμε δική μας απόδειξη.
            Write-Result 2 "wrong" @{ host = $Address }
        }
        $proof = Get-Mac $key "SICM-check" $parts
        Send-Message $ssl @{ type = "check"; proof = [Convert]::ToBase64String($proof) }
        $reply = Read-Message $ssl
        if ($reply.type -eq "ok") {
            $hex = -join ($certFp | ForEach-Object { $_.ToString("x2") })
            Write-Result 0 "ok" @{ host = $Address; fingerprint = $hex }
        }
        if ($reply.type -eq "rejected" -and $reply.reason -eq "code") { Write-Result 2 "wrong" @{ host = $Address } }
        if ($reply.type -eq "rejected" -and $reply.reason -eq "busy") { Write-Result 3 "busy" @{ host = $Address } }
        Write-Result 5 "error" @{ host = $Address; reason = "reply" }
    } finally {
        $ssl.Dispose()
        $client.Close()
    }
}

# ------------------------------------------------------------------ κύριο
try {
    $ManagerHost = $ManagerHost.Trim()
    if ($Action -eq "find") {
        if ($ManagerHost) {
            if (Test-Port $ManagerHost $Port 3000) { Write-Result 0 "ok" @{ host = $ManagerHost } }
            Write-Result 1 "noanswer" @{ host = $ManagerHost }
        }
        $managers = Find-Managers
        if ($managers.Count -eq 0) { Write-Result 1 "none" }
        $ids = @($managers.Values | Select-Object -Unique)
        if ($ids.Count -gt 1) { Write-Result 4 "many" @{ hosts = (($managers.Keys | Sort-Object) -join ",") } }
        if ($managers.Count -gt 1) {
            # Ίδιο ID από πολλές διευθύνσεις: πιθανή πλαστοπροσωπία (όπως ο Client).
            Write-Result 4 "many" @{ hosts = (($managers.Keys | Sort-Object) -join ",") }
        }
        Write-Result 0 "ok" @{ host = @($managers.Keys)[0] }
    }
    if (-not $ManagerHost) { Write-Result 5 "error" @{ reason = "host" } }
    $value = Get-NormalizedCode $Code
    if (-not $value) { Write-Result 2 "wrong" @{ host = $ManagerHost; reason = "format" } }
    Test-InstallCode $ManagerHost $value
} catch {
    $reason = ($_.Exception.Message -replace "[\r\n=]", " ")
    if ($reason.Length -gt 200) { $reason = $reason.Substring(0, 200) }
    Write-Result 5 "error" @{ host = $ManagerHost; reason = $reason }
}
