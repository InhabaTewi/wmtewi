[CmdletBinding()]
param(
    [string]$BaseUrl = "http://127.0.0.1:8000",
    [string]$ChannelToken = "dev-qq-channel-token",
    [int]$MessageId = 90001,
    [switch]$Group
)

$event = @{
    post_type = "message"
    message_type = if ($Group) { "group" } else { "private" }
    user_id = 10001
    message_id = $MessageId
    time = 1727800000
    message = "T09 NapCat callback fixture"
    raw_message = "T09 NapCat callback fixture"
    sender = @{ nickname = "T09 fixture"; card = "T09 group fixture" }
}
if ($Group) { $event.group_id = 9001 }

$uri = "$($BaseUrl.TrimEnd('/'))/channels/qq/onebot/events"
$response = Invoke-RestMethod -Method Post -Uri $uri -Headers @{ Authorization = "Bearer $ChannelToken" } -ContentType "application/json" -Body ($event | ConvertTo-Json -Depth 4)
[pscustomobject]@{
    action = $response.action
    outbound_status = $response.outbound.status
    message = $response.message
} | ConvertTo-Json -Compress