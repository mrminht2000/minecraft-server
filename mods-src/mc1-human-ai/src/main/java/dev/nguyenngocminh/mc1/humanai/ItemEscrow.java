package dev.nguyenngocminh.mc1.humanai;

import net.minecraft.core.HolderLookup;
import net.minecraft.nbt.CompoundTag;
import net.minecraft.nbt.ListTag;
import net.minecraft.nbt.NbtOps;
import net.minecraft.nbt.Tag;
import net.minecraft.resources.RegistryOps;
import net.minecraft.world.item.ItemStack;

import java.util.ArrayList;
import java.util.List;

/**
 * Full-component ItemStack escrow persisted atomically with worker contracts at AFTER_SAVE (H0.4).
 * Preserves enchantments, custom names, damage, and nested Shulker contents via ItemStack.CODEC.
 */
public final class ItemEscrow {

    private final List<ItemStack> stacks = new ArrayList<>();
    /** Saved items this server cannot read right now; written back unchanged instead of being dropped. */
    private final List<Tag> unreadable = new ArrayList<>();

    public synchronized void add(ItemStack stack) {
        if (stack == null || stack.isEmpty()) {
            return;
        }
        ItemStack copy = stack.copy();
        for (ItemStack existing : stacks) {
            if (ItemStack.isSameItemSameComponents(existing, copy) && existing.getCount() < existing.getMaxStackSize()) {
                int space = existing.getMaxStackSize() - existing.getCount();
                int move = Math.min(space, copy.getCount());
                existing.grow(move);
                copy.shrink(move);
                if (copy.isEmpty()) {
                    return;
                }
            }
        }
        while (!copy.isEmpty()) {
            int take = Math.min(copy.getMaxStackSize(), copy.getCount());
            stacks.add(copy.copyWithCount(take));
            copy.shrink(take);
        }
    }

    public synchronized List<ItemStack> drainAll() {
        List<ItemStack> out = new ArrayList<>(stacks.size());
        for (ItemStack st : stacks) {
            if (!st.isEmpty()) {
                out.add(st.copy());
            }
        }
        stacks.clear();
        return out;
    }

    public synchronized List<ItemStack> snapshot() {
        List<ItemStack> out = new ArrayList<>(stacks.size());
        for (ItemStack st : stacks) {
            if (!st.isEmpty()) {
                out.add(st.copy());
            }
        }
        return out;
    }

    public synchronized boolean isEmpty() {
        return stacks.isEmpty();
    }

    public synchronized boolean hasUnreadable() {
        return !unreadable.isEmpty();
    }

    public synchronized int auditTotalCount() {
        int total = 0;
        for (ItemStack st : stacks) {
            if (!st.isEmpty()) {
                total += st.getCount();
            }
        }
        return total;
    }

    public synchronized ItemStack consumeOne(java.util.function.Predicate<ItemStack> matcher) {
        for (int i = 0; i < stacks.size(); i++) {
            ItemStack st = stacks.get(i);
            if (!st.isEmpty() && matcher.test(st)) {
                ItemStack one = st.copyWithCount(1);
                st.shrink(1);
                if (st.isEmpty()) {
                    stacks.remove(i);
                }
                return one;
            }
        }
        return ItemStack.EMPTY;
    }

    public synchronized int stackCount() {
        return stacks.size();
    }

    public synchronized void clear() {
        stacks.clear();
    }

    public synchronized ListTag save(HolderLookup.Provider registries) {
        ListTag list = new ListTag();
        RegistryOps<Tag> ops = RegistryOps.create(NbtOps.INSTANCE, registries);
        for (ItemStack st : stacks) {
            if (st == null || st.isEmpty()) continue;
            ItemStack.CODEC.encodeStart(ops, st)
                    .resultOrPartial(err -> HumanAiManager.LOGGER.warn("[MC1-HUMAN-AI] ItemEscrow encode skip: {}", err))
                    .ifPresent(list::add);
        }
        list.addAll(unreadable);
        return list;
    }

    public synchronized void load(ListTag list, HolderLookup.Provider registries) {
        stacks.clear();
        unreadable.clear();
        if (list == null || list.isEmpty()) {
            return;
        }
        RegistryOps<Tag> ops = RegistryOps.create(NbtOps.INSTANCE, registries);
        for (int i = 0; i < list.size(); i++) {
            Tag tag = list.get(i);
            if (!(tag instanceof CompoundTag)) continue;
            ItemStack.CODEC.parse(ops, tag)
                    .resultOrPartial(err -> HumanAiManager.LOGGER.warn("[MC1-HUMAN-AI] ItemEscrow cannot read an item, kept as is: {}", err))
                    .ifPresentOrElse(this::add, () -> unreadable.add(tag));
        }
    }
}
