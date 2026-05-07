package com.planet.patrimonio.mobile.ui

import android.os.Bundle
import android.view.View
import android.webkit.CookieManager
import android.widget.Button
import android.widget.EditText
import android.widget.ProgressBar
import android.widget.TextView
import android.widget.Toast
import androidx.appcompat.app.AppCompatActivity
import androidx.lifecycle.lifecycleScope
import androidx.recyclerview.widget.LinearLayoutManager
import androidx.recyclerview.widget.RecyclerView
import com.planet.patrimonio.mobile.R
import com.planet.patrimonio.mobile.data.OrdensRepository
import com.planet.patrimonio.mobile.data.OrdensResult
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

class OrdensListActivity : AppCompatActivity() {
    private lateinit var repository: OrdensRepository
    private lateinit var adapter: OrdensAdapter
    private lateinit var baseUrl: String

    private lateinit var etStatus: EditText
    private lateinit var etPrioridade: EditText
    private lateinit var progress: ProgressBar
    private lateinit var tvState: TextView
    private lateinit var btnRetry: Button
    private lateinit var recycler: RecyclerView
    private lateinit var tvPage: TextView
    private lateinit var btnPrev: Button
    private lateinit var btnNext: Button

    private var currentStatus = ""
    private var currentPrioridade = ""
    private var currentPage = 1
    private var totalPages = 1

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContentView(R.layout.activity_ordens_list)

        baseUrl = intent.getStringExtra(EXTRA_BASE_URL).orEmpty()
        if (baseUrl.isBlank()) {
            Toast.makeText(this, "URL base invalida.", Toast.LENGTH_LONG).show()
            finish()
            return
        }

        repository = OrdensRepository(applicationContext)
        adapter = OrdensAdapter { item ->
            val intent = android.content.Intent(this, OrdemDetailActivity::class.java).apply {
                putExtra(OrdemDetailActivity.EXTRA_BASE_URL, baseUrl)
                putExtra(OrdemDetailActivity.EXTRA_OS_ID, item.id)
            }
            startActivity(intent)
        }

        etStatus = findViewById(R.id.etStatusOrdens)
        etPrioridade = findViewById(R.id.etPrioridadeOrdens)
        progress = findViewById(R.id.progressOrdens)
        tvState = findViewById(R.id.tvStateOrdens)
        btnRetry = findViewById(R.id.btnRetryOrdens)
        tvPage = findViewById(R.id.tvPageOrdens)
        btnPrev = findViewById(R.id.btnPrevOrdens)
        btnNext = findViewById(R.id.btnNextOrdens)

        recycler = findViewById(R.id.rvOrdens)
        recycler.layoutManager = LinearLayoutManager(this)
        recycler.adapter = adapter
        btnRetry.setOnClickListener { loadData() }

        findViewById<Button>(R.id.btnFiltrarOrdens).setOnClickListener {
            currentStatus = etStatus.text.toString().trim()
            currentPrioridade = etPrioridade.text.toString().trim()
            currentPage = 1
            loadData()
        }

        btnPrev.setOnClickListener {
            if (currentPage > 1) {
                currentPage -= 1
                loadData()
            }
        }

        btnNext.setOnClickListener {
            if (currentPage < totalPages) {
                currentPage += 1
                loadData()
            }
        }

        loadData()
    }

    private fun loadData() {
        val cookieValue = CookieManager.getInstance().getCookie(baseUrl)
        showLoadingState()
        lifecycleScope.launch {
            val result = withContext(Dispatchers.IO) {
                repository.fetch(
                    baseUrl = baseUrl,
                    cookieValue = cookieValue,
                    status = currentStatus,
                    prioridade = currentPrioridade,
                    page = currentPage,
                    perPage = 20
                )
            }

            when (result) {
                is OrdensResult.Success -> {
                    adapter.submitList(result.items)
                    totalPages = if (result.pages <= 0) 1 else result.pages
                    currentPage = result.page
                    tvPage.text = getString(R.string.label_pagina, currentPage, totalPages)
                    if (result.items.isEmpty()) {
                        showMessageState(getString(R.string.state_empty_ordens), showRetry = false)
                    } else {
                        showContentState()
                    }
                    btnPrev.isEnabled = currentPage > 1
                    btnNext.isEnabled = currentPage < totalPages
                }
                OrdensResult.Unauthorized -> {
                    Toast.makeText(
                        this@OrdensListActivity,
                        "Sessao expirada. Faca login novamente no painel web.",
                        Toast.LENGTH_LONG
                    ).show()
                    finish()
                }
                OrdensResult.Error -> {
                    showMessageState(getString(R.string.state_error_generic), showRetry = true)
                }
            }
        }
    }

    private fun showLoadingState() {
        progress.visibility = View.VISIBLE
        tvState.visibility = View.VISIBLE
        tvState.text = getString(R.string.state_loading)
        btnRetry.visibility = View.GONE
        recycler.visibility = View.GONE
    }

    private fun showContentState() {
        progress.visibility = View.GONE
        tvState.visibility = View.GONE
        btnRetry.visibility = View.GONE
        recycler.visibility = View.VISIBLE
    }

    private fun showMessageState(message: String, showRetry: Boolean) {
        progress.visibility = View.GONE
        tvState.visibility = View.VISIBLE
        tvState.text = message
        btnRetry.visibility = if (showRetry) View.VISIBLE else View.GONE
        recycler.visibility = View.GONE
    }

    companion object {
        const val EXTRA_BASE_URL = "extra_base_url"
    }
}
