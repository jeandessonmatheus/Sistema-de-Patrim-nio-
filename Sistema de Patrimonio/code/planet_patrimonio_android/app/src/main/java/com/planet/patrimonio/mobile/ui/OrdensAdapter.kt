package com.planet.patrimonio.mobile.ui

import android.view.LayoutInflater
import android.view.View
import android.view.ViewGroup
import android.widget.TextView
import androidx.recyclerview.widget.RecyclerView
import com.planet.patrimonio.mobile.R
import com.planet.patrimonio.mobile.data.OrdemServicoListItem

class OrdensAdapter(
    private val onItemClick: (OrdemServicoListItem) -> Unit
) : RecyclerView.Adapter<OrdensAdapter.OrdemViewHolder>() {
    private val items = mutableListOf<OrdemServicoListItem>()

    fun submitList(newItems: List<OrdemServicoListItem>) {
        items.clear()
        items.addAll(newItems)
        notifyDataSetChanged()
    }

    override fun onCreateViewHolder(parent: ViewGroup, viewType: Int): OrdemViewHolder {
        val view = LayoutInflater.from(parent.context).inflate(R.layout.item_ordem, parent, false)
        return OrdemViewHolder(view)
    }

    override fun onBindViewHolder(holder: OrdemViewHolder, position: Int) {
        holder.bind(items[position], onItemClick)
    }

    override fun getItemCount(): Int = items.size

    class OrdemViewHolder(itemView: View) : RecyclerView.ViewHolder(itemView) {
        private val numero: TextView = itemView.findViewById(R.id.tvOsNumero)
        private val ativo: TextView = itemView.findViewById(R.id.tvOsAtivo)
        private val meta: TextView = itemView.findViewById(R.id.tvOsMeta)

        fun bind(item: OrdemServicoListItem, onClick: (OrdemServicoListItem) -> Unit) {
            numero.text = item.numeroOs
            ativo.text = "Ativo: ${item.ativo ?: "-"}"
            val atrasada = if (item.atrasada) "Sim" else "Nao"
            meta.text = "Status: ${item.status} | Prioridade: ${item.prioridade} | Atrasada: $atrasada"
            itemView.setOnClickListener { onClick(item) }
        }
    }
}
