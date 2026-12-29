/*=====================================================
SUMMARY: Lab 2.3 - DNS and Load Balancing Parameters
DESCRIPTION: Default parameter set for main.bicep
EXAMPLE: .\scripts\Deploy-Bicep.ps1
AUTHOR/S: Marcin Biszczanik
VERSION: 0.1.0
======================================================*/

using '../main.bicep'

param parLocation = readEnvironmentVariable('SKYCRAFT_LOCATION', 'swedencentral')
