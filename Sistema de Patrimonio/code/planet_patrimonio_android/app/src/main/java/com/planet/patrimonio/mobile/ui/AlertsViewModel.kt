package com.planet.patrimonio.mobile.ui

import androidx.lifecycle.ViewModel
import androidx.lifecycle.ViewModelProvider
import androidx.lifecycle.viewModelScope
import com.planet.patrimonio.mobile.data.AlertsRepository
import com.planet.patrimonio.mobile.data.AlertsResult
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

sealed class AlertsUiState {
    object Idle : AlertsUiState()
    object Loading : AlertsUiState()
    data class Success(val result: AlertsResult) : AlertsUiState()
}

class AlertsViewModel(private val repository: AlertsRepository) : ViewModel() {
    private val _uiState = MutableStateFlow<AlertsUiState>(AlertsUiState.Idle)
    val uiState: StateFlow<AlertsUiState> = _uiState

    fun fetch(baseUrl: String, cookieValue: String?) {
        _uiState.value = AlertsUiState.Loading
        viewModelScope.launch {
            val result = withContext(Dispatchers.IO) {
                repository.fetch(baseUrl, cookieValue)
            }
            _uiState.value = AlertsUiState.Success(result)
        }
    }
}

class AlertsViewModelFactory(private val repository: AlertsRepository) : ViewModelProvider.Factory {
    override fun <T : ViewModel> create(modelClass: Class<T>): T {
        if (modelClass.isAssignableFrom(AlertsViewModel::class.java)) {
            @Suppress("UNCHECKED_CAST")
            return AlertsViewModel(repository) as T
        }
        throw IllegalArgumentException("Unknown ViewModel class: ${modelClass.name}")
    }
}
