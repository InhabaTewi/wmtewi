$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Windows.Forms

[System.Windows.Forms.Application]::EnableVisualStyles()
$form = New-Object System.Windows.Forms.Form
$form.Text = 'WMTEWI R12-C Desktop Agent Dynamic Test'
$form.Name = 'wmtewiDynamicAgentTest'
$form.ClientSize = New-Object System.Drawing.Size(620, 430)
$form.StartPosition = 'Manual'
$form.Location = New-Object System.Drawing.Point(160, 140)
$form.AutoScaleMode = [System.Windows.Forms.AutoScaleMode]::Dpi

$projectLabel = New-Object System.Windows.Forms.Label
$projectLabel.Name = 'projectNameLabel'
$projectLabel.Text = 'Project name'
$projectLabel.AccessibleName = 'Project name'
$projectLabel.Size = New-Object System.Drawing.Size(140, 26)

$projectName = New-Object System.Windows.Forms.TextBox
$projectName.Name = 'project_name'
$projectName.AccessibleName = 'Project name'
$projectName.Size = New-Object System.Drawing.Size(360, 26)

$priorityLabel = New-Object System.Windows.Forms.Label
$priorityLabel.Name = 'priorityLabel'
$priorityLabel.Text = 'Priority'
$priorityLabel.AccessibleName = 'Priority'
$priorityLabel.Size = New-Object System.Drawing.Size(140, 26)

$priority = New-Object System.Windows.Forms.ComboBox
$priority.Name = 'priority'
$priority.AccessibleName = 'Priority'
$priority.DropDownStyle = [System.Windows.Forms.ComboBoxStyle]::DropDownList
[void]$priority.Items.AddRange([string[]]@('Low', 'Medium', 'High'))
$priority.Size = New-Object System.Drawing.Size(360, 26)

$notesLabel = New-Object System.Windows.Forms.Label
$notesLabel.Name = 'notesLabel'
$notesLabel.Text = 'Notes'
$notesLabel.AccessibleName = 'Notes'
$notesLabel.Size = New-Object System.Drawing.Size(140, 26)

$notes = New-Object System.Windows.Forms.TextBox
$notes.Name = 'notes'
$notes.AccessibleName = 'Notes'
$notes.Multiline = $true
$notes.Size = New-Object System.Drawing.Size(360, 58)

$status = New-Object System.Windows.Forms.Label
$status.Name = 'resultStatus'
$status.Text = 'Ready'
$status.AccessibleName = 'Result status'
$status.Size = New-Object System.Drawing.Size(570, 30)

$submit = New-Object System.Windows.Forms.Button
$submit.Name = 'submit'
$submit.Text = 'Submit isolated test'
$submit.AccessibleName = 'Submit'
$submit.Size = New-Object System.Drawing.Size(170, 34)
$submit.Add_Click({
    $status.Text = 'Submitted'
    $status.AccessibleName = 'Submitted'
    $submit.Enabled = $false
})

$rearrange = New-Object System.Windows.Forms.Button
$rearrange.Name = 'rearrangeLayout'
$rearrange.Text = 'Rearrange fields'
$rearrange.AccessibleName = 'Rearrange test fields'
$rearrange.Size = New-Object System.Drawing.Size(170, 34)

$reset = New-Object System.Windows.Forms.Button
$reset.Name = 'resetForm'
$reset.Text = 'Reset test form'
$reset.AccessibleName = 'Reset test form'
$reset.Size = New-Object System.Drawing.Size(170, 34)

$controls = @(
    $projectLabel, $projectName,
    $priorityLabel, $priority,
    $notesLabel, $notes,
    $status, $submit, $rearrange, $reset
)
$form.Controls.AddRange([System.Windows.Forms.Control[]]$controls)
$script:previousOrder = @()

function Set-DynamicLayout {
    do {
        $rows = @(0, 1, 2) | Sort-Object { Get-Random }
    } while (($rows -join ',') -eq ($script:previousOrder -join ','))
    $script:previousOrder = $rows
    $fieldControls = @(
        @($projectLabel, $projectName),
        @($priorityLabel, $priority),
        @($notesLabel, $notes)
    )
    for ($i = 0; $i -lt $rows.Count; $i++) {
        $row = $rows[$i]
        $y = 34 + ($i * 82)
        $fieldControls[$row][0].Location = [System.Drawing.Point]::new(24, $y)
        $fieldControls[$row][1].Location = [System.Drawing.Point]::new(184, ($y - 4))
    }
    $status.Location = New-Object System.Drawing.Point(24, 288)
    $rearrange.Location = New-Object System.Drawing.Point(24, 344)
    $reset.Location = New-Object System.Drawing.Point(220, 344)
    $submit.Location = New-Object System.Drawing.Point(424, 344)
}

$rearrange.Add_Click({ Set-DynamicLayout })
$projectName.Add_Leave({ Set-DynamicLayout })
$priority.Add_SelectionChangeCommitted({ Set-DynamicLayout })
$notes.Add_Leave({ Set-DynamicLayout })
$reset.Add_Click({
    $projectName.Clear()
    $priority.SelectedIndex = -1
    $notes.Clear()
    $status.Text = 'Ready'
    $status.AccessibleName = 'Result status'
    $submit.Enabled = $true
    Set-DynamicLayout
})

Set-DynamicLayout
[System.Windows.Forms.Application]::Run($form)
