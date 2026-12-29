/*=====================================================
SUMMARY: Lab 1.3 - Governance Parameters
DESCRIPTION: Default parameter set for main.bicep
EXAMPLE: .\scripts\Deploy-Bicep.ps1
AUTHOR/S: Marcin Biszczanik
VERSION: 0.1.0
======================================================*/

using '../main.bicep'

param parLocation = readEnvironmentVariable('SKYCRAFT_LOCATION', 'swedencentral')
param parAllowedLocations = [
  parLocation
  readEnvironmentVariable('SKYCRAFT_SECONDARY_LOCATION', 'northeurope')
]
