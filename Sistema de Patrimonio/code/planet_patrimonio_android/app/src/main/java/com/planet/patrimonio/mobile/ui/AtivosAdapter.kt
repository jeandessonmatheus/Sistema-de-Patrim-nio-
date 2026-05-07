package com.planet.patrimonio.mobile.ui

import android.view.LayoutInflater
import android.view.View
import android.view.ViewGroup
import android.widget.TextView
import androidx.recyclerview.widget.RecyclerView
import com.planet.patrimonio.mobile.R
import com.planet.patrimonio.mobile.data.AtivoListItem

class AtivosAdapter(
    private val onItemClick: (AtivoListItem) -> Unit
) : RecyclerView.Adapter<AtivosAdapter.AtivoViewHolder>() {
    private val items = mutableListOf<AtivoListItem>()

    fun submitList(newItems: List<AtivoListItem>) {
        items.clear()
        items.addAll(newItems)
        notifyDataSetChanged()
    }

    override fun onCreateViewHolder(parent: ViewGroup, viewType: Int): AtivoViewHolder {
        val view = LayoutInflater.from(parent.context).inflate(R.layout.item_ativo, parent, false)
        return AtivoViewHolder(view)
    }

    override fun onBindViewHolder(holder: AtivoViewHolder, position: Int) {
        holder.bind(items[position], onItemClick)
    }

    override fun getItemCount(): Int = items.size

    class AtivoViewHolder(itemView: View) : RecyclerView.ViewHolder(itemView) {
        private val nome: TextView = itemView.findViewById(R.id.tvAtivoNome)
        private val patrimonio: TextView = itemView.findViewById(R.id.tvAtivoPatrimonio)
        private val meta: TextView = itemView.findViewById(R.id.tvAtivoMeta)

        fun bind(item: AtivoListItem, onClick: (AtivoListItem) -> Unit) {
            nome.text = item.nome
            patrimonio.text = "Patrimonio: ${item.numeroPatrimonio}"
            meta.text = "Status: ${item.status} | Setor: ${item.setor ?: "-"}"
            itemView.setOnClickListener { onClick(item) }
        }
    }
}
