[CmdletBinding()]
param(
    [int]$Port = 8000,
    [string]$ChannelToken = "dev-qq-channel-token",
    [switch]$Group
)

$event = @{
    post_type = "message"
    message_type = if ($Group) { "group" } else { "private" }
    user_id = 10001
    message_id = 90001
    time = 1727800000
    message = "T09 QQ fixture message"
    raw_message = "T09 QQ fixture message"
    sender = @{ nickname = "T09 fixture"; card = "T09 group fixture" }
}
if ($Group) { $event.group_id = 9001 }

$response = Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:$Port/channels/qq/onebot/events" -Headers @{ Authorization = "Bearer $ChannelToken" } -ContentType "application/json" -Body ($event | ConvertTo-Json -Depth 4)
$response | ConvertTo-Json -Compress