$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Windows.Forms

[System.Windows.Forms.Application]::EnableVisualStyles()
$form = New-Object System.Windows.Forms.Form
$form.Text = 'WMTEWI Desktop Agent Isolated Form'
$form.Name = 'wmtewiTestForm'
$form.ClientSize = New-Object System.Drawing.Size(560, 320)
$form.StartPosition = 'Manual'
$form.Location = New-Object System.Drawing.Point(120, 120)
$form.AutoScaleMode = [System.Windows.Forms.AutoScaleMode]::Dpi

$nameLabel = New-Object System.Windows.Forms.Label
$nameLabel.Name = 'displayNameLabel'
$nameLabel.Text = 'Display name'
$nameLabel.AccessibleName = 'Display name'
$nameLabel.Location = New-Object System.Drawing.Point(24, 28)
$nameLabel.Size = New-Object System.Drawing.Size(140, 24)
$form.Controls.Add($nameLabel)

$nameInput = New-Object System.Windows.Forms.TextBox
$nameInput.Name = 'displayName'
$nameInput.AccessibleName = 'Display name'
$nameInput.Text = 'Synthetic User'
$nameInput.Location = New-Object System.Drawing.Point(176, 24)
$nameInput.Size = New-Object System.Drawing.Size(340, 26)
$form.Controls.Add($nameInput)

$modeLabel = New-Object System.Windows.Forms.Label
$modeLabel.Name = 'responseModeLabel'
$modeLabel.Text = 'Response mode'
$modeLabel.AccessibleName = 'Response mode'
$modeLabel.Location = New-Object System.Drawing.Point(24, 76)
$modeLabel.Size = New-Object System.Drawing.Size(140, 24)
$form.Controls.Add($modeLabel)

$modeInput = New-Object System.Windows.Forms.ComboBox
$modeInput.Name = 'responseMode'
$modeInput.AccessibleName = 'Response mode'
$modeInput.DropDownStyle = [System.Windows.Forms.ComboBoxStyle]::DropDownList
[void]$modeInput.Items.AddRange([string[]]@('Brief', 'Friendly', 'Detailed'))
$modeInput.SelectedIndex = 0
$modeInput.Location = New-Object System.Drawing.Point(176, 72)
$modeInput.Size = New-Object System.Drawing.Size(340, 26)
$form.Controls.Add($modeInput)

$status = New-Object System.Windows.Forms.Label
$status.Name = 'resultStatus'
$status.Text = 'Ready'
$status.AccessibleName = 'Result status'
$status.Location = New-Object System.Drawing.Point(24, 128)
$status.Size = New-Object System.Drawing.Size(492, 32)
$form.Controls.Add($status)

$submit = New-Object System.Windows.Forms.Button
$submit.Name = 'testSubmit'
$submit.Text = 'Submit isolated test'
$submit.AccessibleName = 'Submit isolated test'
$submit.Location = New-Object System.Drawing.Point(352, 204)
$submit.Size = New-Object System.Drawing.Size(164, 36)
$submit.Add_Click({
    $status.Text = 'Submitted'
    $status.AccessibleName = 'Submitted'
    $submit.Enabled = $false
})
$form.Controls.Add($submit)

[System.Windows.Forms.Application]::Run($form)
